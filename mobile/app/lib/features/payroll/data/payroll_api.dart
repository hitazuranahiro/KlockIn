import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';

import '../../../core/api/api_failure.dart';
import '../../../core/api/pagination.dart';
import '../../../core/auth/session.dart';
import 'payroll_models.dart';

class PayrollApi {
  PayrollApi(this._dio);

  final Dio _dio;

  Future<List<PayslipSummary>> fetchPayslips() async {
    try {
      final payslips = await allApiPages(
        _dio,
        '/payroll/payslip/',
        PayslipSummary.fromJson,
      );
      payslips.sort((a, b) => b.endDate.compareTo(a.endDate));
      return payslips;
    } on DioException catch (e) {
      final failure = e.error;
      throw failure is ApiFailure ? failure : const ApiUnknown();
    }
  }

  Future<PayslipDetail> fetchPayslip(int id) async {
    try {
      final response = await _dio.get<dynamic>('/payroll/payslip/$id');
      final detail = PayslipDetail.fromJson(response.data);
      if (detail == null) throw const ApiIncompatibleServer();
      return detail;
    } on DioException catch (e) {
      final failure = e.error;
      throw failure is ApiFailure ? failure : const ApiUnknown();
    }
  }
}

final payrollApiProvider = Provider<PayrollApi>(
  (ref) => PayrollApi(ref.watch(apiClientProvider).dio),
);

// Recheck payroll access when an employee returns to a closed payslip screen.
final payslipsProvider = FutureProvider.autoDispose<List<PayslipSummary>>((
  ref,
) {
  return ref.watch(payrollApiProvider).fetchPayslips();
});

final payslipProvider = FutureProvider.autoDispose.family<PayslipDetail, int>(
  (ref, id) => ref.watch(payrollApiProvider).fetchPayslip(id),
  retry: (count, error) {
    if (error is ApiForbidden) return null;
    return ProviderContainer.defaultRetry(count, error);
  },
);

/// The configured currency symbol, when the server tells us.
///
/// Not guessed. `PayrollSettings.currency_symbol` is per-install and defaults
/// to `$`, so rendering a payslip in an assumed currency would be wrong for
/// most deployments -- and a wrong currency on a payslip is worse than none.
final currencySymbolProvider = Provider<String?>((ref) {
  return ref.watch(sessionProvider)?.capabilities.currencySymbol;
});
