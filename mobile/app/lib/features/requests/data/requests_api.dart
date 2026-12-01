import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_failure.dart';
import '../../../core/api/pagination.dart';
import '../../../core/auth/session.dart';
import '../../attendance/data/missed_punch_models.dart';
import 'request_models.dart';

class RequestsApi {
  RequestsApi(this._dio);

  final Dio _dio;

  /// Combine the request sources into one list.
  ///
  /// They are fetched concurrently, and a failure in any one does not take
  /// the screen down: a person with three shift requests should still see
  /// them when the asset service is unhappy. A partial list is far more
  /// useful than an error page, and the alternative -- all-or-nothing --
  /// makes the whole tab hostage to the least reliable endpoint.
  Future<RequestInbox> fetchInbox() async {
    final results = await Future.wait([
      _collect(
        RequestKind.shift,
        '/base/shift-requests/',
        (v) => WorkRequest.fromShiftLike(v, RequestKind.shift),
      ),
      _collect(
        RequestKind.workType,
        '/base/worktype-requests/',
        (v) => WorkRequest.fromShiftLike(v, RequestKind.workType),
      ),
      _collect(
        RequestKind.asset,
        '/asset/asset-requests/',
        WorkRequest.fromAssetRequest,
      ),
      // Note the spelling: the server's route really is "reimbusement".
      _collect(
        RequestKind.reimbursement,
        '/payroll/reimbusement/',
        WorkRequest.fromReimbursement,
      ),
      _collect(
        RequestKind.attendance,
        missedPunchPath,
        WorkRequest.fromMissedPunch,
      ),
    ]);

    final merged = results.expand((r) => r.requests).toList()
      // Newest first, and anything undated last rather than pinned to the top
      // by a null sorting as epoch.
      ..sort((a, b) {
        if (a.date == null && b.date == null) return 0;
        if (a.date == null) return 1;
        if (b.date == null) return -1;
        return b.date!.compareTo(a.date!);
      });

    final missing = results.where((r) => r.error != null).toList();
    if (missing.length == results.length && merged.isEmpty) {
      throw missing.first.error!;
    }
    return RequestInbox(
      requests: merged,
      incompleteSources: missing.map((r) => r.kind).toList(),
    );
  }

  Future<({RequestKind kind, List<WorkRequest> requests, ApiFailure? error})>
  _collect(
    RequestKind kind,
    String path,
    WorkRequest? Function(Object?) parse,
  ) async {
    final results = <WorkRequest>[];
    try {
      await for (final page in apiPages(_dio, path, parse)) {
        results.addAll(page);
      }
    } on DioException catch (error) {
      final failure = error.error;
      return (
        kind: kind,
        requests: results,
        error: failure is ApiFailure ? failure : const ApiUnknown(),
      );
    } on ApiFailure catch (error) {
      return (kind: kind, requests: results, error: error);
    }
    return (kind: kind, requests: results, error: null);
  }

  // --- lookups for the create screens ---------------------------------

  Future<List<RequestOption>> fetchShifts() =>
      _list('/base/employee-shift/', RequestOption.fromShift);

  Future<List<RequestOption>> fetchWorkTypes() =>
      _list('/base/worktypes/', RequestOption.fromWorkType);

  Future<List<AssetCategoryOption>> fetchAssetCategories() =>
      _list('/asset/asset-categories/', AssetCategoryOption.fromJson);

  Future<List<T>> _list<T>(String path, T? Function(Object?) parse) async {
    try {
      return await allApiPages(_dio, path, parse);
    } on DioException catch (e) {
      final failure = e.error;
      throw failure is ApiFailure ? failure : const ApiUnknown();
    }
  }

  List<T> _items<T>(Object? body, T? Function(Object?) parse) {
    final raw = switch (body) {
      final Map<String, dynamic> map => map['results'],
      final List list => list,
      _ => null,
    };
    if (raw is! List) return const [];
    return raw.map(parse).whereType<T>().toList();
  }

  // --- creating a request ------------------------------------------------

  // employeeId is always sent explicitly: the server only auto-fills it for
  // callers without add-permission on the request, so a manager or HR user
  // (who has that permission for everyone) submitting for themselves would
  // otherwise create an orphaned request with employee_id null. Verified
  // live: without it the created record had employee_id: null; with it,
  // correctly attributed.
  Future<void> submitShiftOrWorkType(
    ShiftOrWorkTypeRequest draft,
    int employeeId,
  ) async {
    try {
      await _dio.post<dynamic>(draft.path, data: draft.toJson(employeeId));
    } on DioException catch (e) {
      final failure = e.error;
      final mapped = failure is ApiFailure ? failure : const ApiUnknown();
      // Work-type create saves the request, *then* notifies the reporting
      // manager -- and answers 400 with an empty body if that fails (no
      // manager, no work information). Reporting that as a failure invites
      // a retry and a duplicate, so look for the request first. Only for
      // the empty-body case: real validation errors arrive as ApiValidation.
      if (!draft.forShift &&
          mapped is ApiUnknown &&
          await _workTypeRequestExists(draft, employeeId)) {
        return;
      }
      throw mapped;
    }
  }

  Future<bool> _workTypeRequestExists(
    ShiftOrWorkTypeRequest draft,
    int employeeId,
  ) async {
    final wanted = draft.toJson(employeeId)['requested_date'];
    try {
      final response = await _dio.get<dynamic>(
        '/base/worktype-requests/',
        queryParameters: {'page_size': 100},
      );
      return _items<Map<String, dynamic>>(
        response.data,
        (v) => v is Map<String, dynamic> ? v : null,
      ).any(
        (r) =>
            r['employee_id'] == employeeId &&
            r['work_type_id'] == draft.requestedId &&
            r['requested_date'] == wanted &&
            r['approved'] != true &&
            r['canceled'] != true,
      );
    } on DioException {
      return false;
    }
  }

  Future<void> submitAssetRequest(
    AssetRequestDraft draft,
    int employeeId,
  ) async {
    try {
      await _dio.post<dynamic>(
        '/asset/asset-requests/',
        data: draft.toJson(employeeId),
      );
    } on DioException catch (e) {
      final failure = e.error;
      throw failure is ApiFailure ? failure : const ApiUnknown();
    }
  }

  Future<void> submitReimbursement(
    ReimbursementDraft draft,
    int employeeId, {
    required Uint8List receipt,
  }) async {
    try {
      await _dio.post<dynamic>(
        '/payroll/reimbusement/',
        data: FormData.fromMap({
          ...draft.toJson(employeeId),
          'attachment': MultipartFile.fromBytes(
            receipt,
            filename: 'receipt.jpg',
          ),
        }),
      );
    } on DioException catch (e) {
      final failure = e.error;
      throw failure is ApiFailure ? failure : const ApiUnknown();
    }
  }
}

final requestsApiProvider = Provider<RequestsApi>(
  (ref) => RequestsApi(ref.watch(apiClientProvider).dio),
);

final requestInboxProvider = FutureProvider<RequestInbox>((ref) {
  return ref.watch(requestsApiProvider).fetchInbox();
});

final shiftOptionsProvider = FutureProvider<List<RequestOption>>((ref) {
  return ref.watch(requestsApiProvider).fetchShifts();
});

final workTypeOptionsProvider = FutureProvider<List<RequestOption>>((ref) {
  return ref.watch(requestsApiProvider).fetchWorkTypes();
});

final assetCategoryOptionsProvider = FutureProvider<List<AssetCategoryOption>>((
  ref,
) {
  return ref.watch(requestsApiProvider).fetchAssetCategories();
});
