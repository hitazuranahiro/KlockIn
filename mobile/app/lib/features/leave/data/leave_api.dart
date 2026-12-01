import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_failure.dart';
import '../../../core/api/pagination.dart';
import '../../../core/auth/session.dart';
import 'leave_models.dart';

class LeaveApi {
  LeaveApi(this._dio);

  final Dio _dio;

  /// Loads the employee's balances and requests alongside the holiday calendar.
  Future<LeaveOverview> fetchOverview() async {
    try {
      final balances = allApiPages(
        _dio,
        '/leave/available-leave/',
        LeaveBalance.fromJson,
      );
      final requests = allApiPages(
        _dio,
        '/leave/user-request/',
        LeaveRequestSummary.fromJson,
      );
      final holidays = _holidays();
      await Future.wait([balances, requests, holidays]);

      return LeaveOverview(
        balances: await balances,
        requests: await requests,
        holidays: _upcoming(await holidays),
      );
    } on DioException catch (e) {
      final failure = e.error;
      throw failure is ApiFailure ? failure : const ApiUnknown();
    }
  }

  Future<List<Holiday>> _holidays() async {
    try {
      return await allApiPages(_dio, '/leave/holiday/', Holiday.fromJson);
    } on DioException catch (error) {
      // Some roles can manage their leave without viewing the holiday calendar.
      if (error.response?.statusCode == 403) return const [];
      rethrow;
    }
  }

  Future<void> requestAllocation(
    LeaveAllocationRequest request,
    int employeeId,
  ) async {
    try {
      await _dio.post<dynamic>(
        '/leave/user-allocation-request/',
        data: request.toJson(employeeId),
      );
    } on DioException catch (e) {
      final failure = e.error;
      throw failure is ApiFailure ? failure : const ApiUnknown();
    }
  }

  /// Books the leave. Returns the new request's id, for Undo; null if the
  /// server did not say.
  Future<int?> apply(LeaveApplication application, int employeeId) async {
    try {
      final response = await _dio.post<dynamic>(
        '/leave/user-request/',
        data: application.toJson(employeeId),
      );
      final body = response.data;
      final id = body is Map ? body['id'] : null;
      return id is int ? id : null;
    } on DioException catch (e) {
      final failure = e.error;
      throw failure is ApiFailure ? failure : const ApiUnknown();
    }
  }

  /// Withdraws a request that is still awaiting approval -- the toast's Undo.
  ///
  /// The server only allows this while the status is "requested", which is
  /// always true inside the few seconds Undo is on screen. The approver was
  /// already notified when the request was created, and that notification is
  /// not recalled.
  Future<void> withdraw(int requestId) async {
    try {
      await _dio.delete<dynamic>('/leave/user-request/$requestId/');
    } on DioException catch (e) {
      final failure = e.error;
      throw failure is ApiFailure ? failure : const ApiUnknown();
    }
  }

  /// Past holidays are history, not plans.
  List<Holiday> _upcoming(List<Holiday> holidays) {
    final today = DateTime.now();
    final cutoff = DateTime(today.year, today.month, today.day);
    return holidays.where((h) => !h.startDate.isBefore(cutoff)).toList()
      ..sort((a, b) => a.startDate.compareTo(b.startDate));
  }
}

final leaveApiProvider = Provider<LeaveApi>(
  (ref) => LeaveApi(ref.watch(apiClientProvider).dio),
);

final leaveOverviewProvider = FutureProvider<LeaveOverview>((ref) {
  return ref.watch(leaveApiProvider).fetchOverview();
});
