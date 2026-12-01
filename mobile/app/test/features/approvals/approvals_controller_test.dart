// Modified for KlockIN by Tomeku, 2026-11-25.
/// Approval decisions stay pending while the user can undo or the server
/// is processing the request.
library;

import 'dart:async';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:klockin/core/api/api_failure.dart';
import 'package:klockin/core/auth/session.dart';
import 'package:klockin/features/approvals/data/approval_models.dart';
import 'package:klockin/features/approvals/data/approvals_api.dart';
import 'package:klockin/features/approvals/data/approvals_controller.dart';
import 'package:klockin/features/auth/data/auth_models.dart';
import 'package:klockin/shared/widgets/toast.dart';

const window = Duration(milliseconds: 40);

const item = ApprovalItem(
  kind: ApprovalKind.leave,
  id: 7,
  employeeId: 13,
  name: 'Arun Menon',
  ask: 'Casual Leave · 2 Oct · 1 day',
);

Session session(String role, {int employeeId = 1}) => Session(
  host: 'https://hr.example.test',
  user: SignedInUser(id: employeeId, fullName: 'Nisha Prakash'),
  capabilities: Capabilities(
    role: role,
    permissions: const {},
    features: const {},
  ),
  isCleartext: false,
  geoFencingEnabled: false,
  faceDetectionEnabled: false,
);

class FakeApi extends ApprovalsApi {
  FakeApi({this.failWith}) : super(Dio());

  final ApiFailure? failWith;
  int fetches = 0;
  Future<ApprovalInbox>? nextInbox;
  Completer<void>? decisionConfirmation;
  final decisions = <(String, bool)>[];

  @override
  Future<ApprovalInbox> fetchInbox({
    required int selfId,
    String? currencySymbol,
  }) async {
    fetches++;
    final override = nextInbox;
    nextInbox = null;
    return override == null ? const ApprovalInbox([item]) : await override;
  }

  @override
  Future<void> decide(ApprovalItem item, {required bool approve}) async {
    decisions.add((item.key, approve));
    await decisionConfirmation?.future;
    if (failWith != null) throw failWith!;
  }
}

class _Session extends SessionController {
  _Session(this.value);

  final Session value;

  @override
  Session? build() => value;

  void switchTo(Session? next) => state = next;
}

class _ShortWindow extends ApprovalsController {
  @override
  Duration get undoWindow => window;
}

ProviderContainer container(FakeApi api, {String role = 'manager'}) {
  final c = ProviderContainer(
    overrides: [
      sessionProvider.overrideWith(() => _Session(session(role))),
      approvalsApiProvider.overrideWithValue(api),
      approvalsProvider.overrideWith(_ShortWindow.new),
    ],
  );
  addTearDown(c.dispose);
  return c;
}

Future<void> pastWindow() => Future.delayed(window * 3);

void main() {
  test('a decision remains pending until the server confirms it', () async {
    final api = FakeApi()..decisionConfirmation = Completer<void>();
    final c = container(api);
    await c.read(approvalsProvider.future);

    c.read(approvalsProvider.notifier).decide(item, approve: true);
    expect(c.read(approvalsProvider).value!.items, [item]);
    expect(c.read(approvalsProvider).value!.pendingDecisions, {
      item.key: ApprovalDecisionPhase.undoable,
    });
    expect(api.decisions, isEmpty);
    expect(c.read(toastProvider)?.text, 'Approval pending');

    await pastWindow();
    expect(api.decisions, [('leave-7', true)]);
    expect(c.read(approvalsProvider).value!.pendingDecisions, {
      item.key: ApprovalDecisionPhase.submitting,
    });
    expect(c.read(toastProvider)?.text, 'Approval pending');

    api.decisionConfirmation!.complete();
    await Future<void>.delayed(Duration.zero);
    expect(c.read(approvalsProvider).value!.items, isEmpty);
    expect(c.read(toastProvider)?.text, "Approved · Arun's leave");
  });

  test('Undo inside the window brings it back and sends nothing', () async {
    final api = FakeApi();
    final c = container(api);
    await c.read(approvalsProvider.future);

    c.read(approvalsProvider.notifier).decide(item, approve: false);
    c.read(toastProvider)!.onUndo!();
    expect(c.read(approvalsProvider).value!.items, [item]);

    await pastWindow();
    expect(api.decisions, isEmpty);
  });

  test('a failed send puts the card back and says why', () async {
    final api = FakeApi(failWith: const ApiForbidden('Not your report.'));
    final c = container(api);
    await c.read(approvalsProvider.future);

    c.read(approvalsProvider.notifier).decide(item, approve: true);
    await pastWindow();

    expect(c.read(approvalsProvider).value!.items, [item]);
    expect(
      c.read(toastProvider)?.text,
      "Couldn't approve Arun's leave: Not your report.",
    );
  });

  test('deciding the same card twice sends it once', () async {
    final api = FakeApi();
    final c = container(api);
    await c.read(approvalsProvider.future);

    final controller = c.read(approvalsProvider.notifier);
    controller.decide(item, approve: true);
    controller.decide(item, approve: false);
    await pastWindow();

    expect(api.decisions, [('leave-7', true)]);
  });

  test('closing the provider scope cancels unsubmitted decisions', () async {
    final api = FakeApi();
    final c = container(api);
    await c.read(approvalsProvider.future);

    c.read(approvalsProvider.notifier).decide(item, approve: true);
    c.dispose();
    await pastWindow();

    expect(api.decisions, isEmpty);
  });

  test(
    'switching accounts cancels an undoable decision and its callbacks',
    () async {
      final api = FakeApi();
      final c = container(api);
      await c.read(approvalsProvider.future);

      c.read(approvalsProvider.notifier).decide(item, approve: true);
      final oldUndo = c.read(toastProvider)!.onUndo!;
      final account = c.read(sessionProvider.notifier) as _Session;
      account.switchTo(session('manager', employeeId: 2));
      await c.read(approvalsProvider.future);

      c.read(approvalsProvider.notifier).decide(item, approve: false);
      oldUndo();
      await pastWindow();

      expect(api.decisions, [('leave-7', false)]);
      expect(c.read(toastProvider)?.text, "Rejected · Arun's leave");
    },
  );

  test('an in-flight result cannot change the next account’s queue', () async {
    final api = FakeApi()..decisionConfirmation = Completer<void>();
    final c = container(api);
    await c.read(approvalsProvider.future);
    c.read(approvalsProvider.notifier).decide(item, approve: true);
    await pastWindow();
    expect(api.decisions, hasLength(1));

    final account = c.read(sessionProvider.notifier) as _Session;
    account.switchTo(session('manager', employeeId: 2));
    await c.read(approvalsProvider.future);

    api.decisionConfirmation!.complete();
    await Future<void>.delayed(Duration.zero);
    expect(c.read(approvalsProvider).value!.items, [item]);
    expect(c.read(approvalsProvider).value!.pendingDecisions, isEmpty);
    expect(c.read(toastProvider)?.text, isNot(startsWith('Approved')));
  });

  test(
    'refresh does not discard decisions or restore a confirmed row',
    () async {
      final api = FakeApi();
      final c = container(api);
      await c.read(approvalsProvider.future);

      final returned = Completer<ApprovalInbox>();
      api.nextInbox = returned.future;
      final controller = c.read(approvalsProvider.notifier);
      controller.decide(item, approve: true);
      final refreshing = controller.refresh();
      await pastWindow();
      expect(api.decisions, [('leave-7', true)]);
      returned.complete(
        const ApprovalInbox([item], unavailableKinds: {ApprovalKind.shift}),
      );
      await refreshing;

      final inbox = c.read(approvalsProvider).value!;
      expect(inbox.items, isEmpty);
      expect(inbox.unavailableKinds, {ApprovalKind.shift});
    },
  );

  test('initial loading and pull to refresh do not race', () async {
    final api = FakeApi();
    final returned = Completer<ApprovalInbox>();
    api.nextInbox = returned.future;
    final c = container(api);

    final loading = c.read(approvalsProvider.future);
    await c.read(approvalsProvider.notifier).refresh();
    expect(api.fetches, 1);

    returned.complete(const ApprovalInbox([item]));
    expect((await loading).items, [item]);
  });

  test('an employee has no queue and triggers no fetch', () async {
    final api = FakeApi();
    final c = container(api, role: 'employee');

    final inbox = await c.read(approvalsProvider.future);
    expect(inbox.items, isEmpty);
    expect(api.fetches, 0);
  });
}
