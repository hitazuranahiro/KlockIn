/// Queues decisions for a short undo window and keeps their status pending
/// until the server responds. The provider outlives the screen, so normal
/// navigation does not discard a decision.
library;

import 'dart:async';

import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_failure.dart';
import '../../../core/auth/session.dart';
import '../../../shared/widgets/toast.dart';
import 'approval_models.dart';
import 'approvals_api.dart';

typedef _ApprovalAccount = ({String host, int employeeId});

_ApprovalAccount? _accountFor(Session? session) {
  if (session == null || !session.capabilities.isManager) return null;
  return (host: session.host, employeeId: session.user.id);
}

class _PendingDecision {
  _PendingDecision(this.item, {required this.approve});

  final ApprovalItem item;
  final bool approve;
  Timer? timer;
  ToastMessage? toast;

  ApprovalDecisionPhase get phase => timer == null
      ? ApprovalDecisionPhase.submitting
      : ApprovalDecisionPhase.undoable;
}

class ApprovalsController extends AsyncNotifier<ApprovalInbox> {
  /// Overridable so tests need not wait out the real toast.
  Duration get undoWindow => ToastController.visibleFor;

  Object? _scope;
  _ApprovalAccount? _account;
  ApprovalInbox _loaded = ApprovalInbox.empty;
  Set<String>? _completedDuringRefresh;
  final Map<String, _PendingDecision> _pending = {};

  @override
  Future<ApprovalInbox> build() async {
    final account = ref.watch(sessionProvider.select(_accountFor));
    final scope = Object();
    _scope = scope;
    _account = account;
    _loaded = ApprovalInbox.empty;
    ref.onDispose(() {
      _scope = null;
      _completedDuringRefresh = null;
      for (final decision in _pending.values) {
        decision.timer?.cancel();
      }
      _pending.clear();
    });

    if (account == null) return ApprovalInbox.empty;
    final inbox = await _fetch(account);
    if (!_isCurrent(scope)) return ApprovalInbox.empty;
    _loaded = inbox;
    return _snapshot();
  }

  bool _isCurrent(Object scope) =>
      identical(_scope, scope) &&
      ref.mounted &&
      _account == _accountFor(ref.read(sessionProvider));

  Future<ApprovalInbox> _fetch(_ApprovalAccount account) => ref
      .read(approvalsApiProvider)
      .fetchInbox(
        selfId: account.employeeId,
        currencySymbol: ref.read(sessionProvider)?.capabilities.currencySymbol,
      );

  Future<void> refresh() async {
    final scope = _scope;
    final account = _account;
    if (account == null || scope == null || !_isCurrent(scope)) return;
    if (!state.hasValue && !state.hasError) return;
    // A decision confirmed during a refresh may still appear in the response
    // from that earlier request.
    final completed = <String>{};
    _completedDuringRefresh = completed;
    try {
      final inbox = await _fetch(account);
      if (!_isCurrent(scope) ||
          !identical(_completedDuringRefresh, completed)) {
        return;
      }
      _loaded = ApprovalInbox(
        inbox.items.where((item) => !completed.contains(item.key)).toList(),
        unavailableKinds: inbox.unavailableKinds,
      );
      _publish();
    } catch (error, stack) {
      if (_isCurrent(scope) && identical(_completedDuringRefresh, completed)) {
        state = AsyncError(error, stack);
      }
    } finally {
      if (identical(_completedDuringRefresh, completed)) {
        _completedDuringRefresh = null;
      }
    }
  }

  ApprovalInbox _snapshot() {
    final items = {for (final item in _loaded.items) item.key: item};
    for (final decision in _pending.values) {
      items.putIfAbsent(decision.item.key, () => decision.item);
    }
    return ApprovalInbox(
      items.values.toList(),
      unavailableKinds: _loaded.unavailableKinds,
      pendingDecisions: {
        for (final entry in _pending.entries) entry.key: entry.value.phase,
      },
    );
  }

  void _publish() => state = AsyncData(_snapshot());

  void decide(ApprovalItem item, {required bool approve}) {
    final scope = _scope;
    if (scope == null || _account == null || !_isCurrent(scope)) return;
    if (_pending.containsKey(item.key) || (!approve && !item.canReject)) return;
    if (!_loaded.items.any((candidate) => candidate.key == item.key)) return;

    final decision = _PendingDecision(item, approve: approve);
    _pending[item.key] = decision;
    decision.timer = Timer(undoWindow, () => _commit(scope, decision));
    _publish();

    ref
        .read(toastProvider.notifier)
        .show(
          approve ? 'Approval pending' : 'Rejection pending',
          onUndo: () => _undo(scope, decision),
        );
    decision.toast = ref.read(toastProvider);
  }

  void undo(ApprovalItem item) {
    final scope = _scope;
    final decision = _pending[item.key];
    if (scope != null && decision != null) _undo(scope, decision);
  }

  void _undo(Object scope, _PendingDecision decision) {
    final key = decision.item.key;
    if (!_isCurrent(scope) || !identical(_pending[key], decision)) return;
    final timer = decision.timer;
    if (timer == null) return;
    timer.cancel();
    _pending.remove(key);
    _publish();
    if (identical(ref.read(toastProvider), decision.toast)) {
      ref.read(toastProvider.notifier).dismiss();
    }
  }

  Future<void> _commit(Object scope, _PendingDecision decision) async {
    final item = decision.item;
    if (!_isCurrent(scope) || !identical(_pending[item.key], decision)) return;
    decision.timer = null;
    _publish();

    final api = ref.read(approvalsApiProvider);
    ApiFailure? failure;
    try {
      await api.decide(item, approve: decision.approve);
    } catch (error) {
      failure = error is ApiFailure ? error : const ApiUnknown();
    }
    if (!_isCurrent(scope) || !identical(_pending[item.key], decision)) return;

    _pending.remove(item.key);
    final subject =
        '${_possessive(item.name)} ${item.kind.label.toLowerCase()}';
    if (failure == null) {
      _completedDuringRefresh?.add(item.key);
      _loaded = ApprovalInbox(
        _loaded.items.where((request) => request.key != item.key).toList(),
        unavailableKinds: _loaded.unavailableKinds,
      );
      final verb = decision.approve ? 'Approved' : 'Rejected';
      ref.read(toastProvider.notifier).show('$verb · $subject');
    } else {
      final verb = decision.approve ? 'approve' : 'reject';
      ref
          .read(toastProvider.notifier)
          .show("Couldn't $verb $subject: ${failure.message}");
    }
    _publish();
  }

  static String _possessive(String name) {
    final first = name.split(' ').first;
    return first.endsWith('s') ? "$first'" : "$first's";
  }
}

final approvalsProvider =
    AsyncNotifierProvider<ApprovalsController, ApprovalInbox>(
      ApprovalsController.new,
    );
