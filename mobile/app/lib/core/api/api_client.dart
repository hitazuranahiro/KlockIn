/// Assembles the Dio stack.
///
/// Order matters: auth first so a 401 is resolved before anything else looks
/// at it, then retry, then the error mapper last so nothing above sees a
/// DioException.
library;

import 'package:dio/dio.dart';

import '../auth/session_lock.dart';
import '../auth/token_store.dart';
import 'auth_interceptor.dart';
import 'error_interceptor.dart';
import 'retry_interceptor.dart';

/// Everything under /api/v1/. The unversioned /api/ alias is deprecated.
const String kApiPrefix = '/api/v1';

class ApiClient {
  ApiClient({
    required TokenStore tokenStore,
    required OnSessionLost onSessionLost,
    SessionLock? sessionLock,
    Dio? dio,
    Dio? refreshDio,
  }) : _dio = dio ?? Dio(),
       _refreshDio = refreshDio ?? Dio() {
    _dio.options
      ..connectTimeout = const Duration(seconds: 15)
      ..receiveTimeout = const Duration(seconds: 30)
      ..headers['Accept'] = 'application/json';

    _refreshDio.options
      ..connectTimeout = const Duration(seconds: 15)
      ..receiveTimeout = const Duration(seconds: 30)
      ..headers['Accept'] = 'application/json';

    _dio.interceptors.addAll([
      AuthInterceptor(
        tokenStore: tokenStore,
        refreshClient: _refreshDio,
        onSessionLost: onSessionLost,
        sessionLock: sessionLock,
      ),
      RetryInterceptor(client: _refreshDio),
      ErrorInterceptor(),
    ]);
  }

  final Dio _dio;
  final Dio _refreshDio;

  Dio get dio => _dio;

  /// Restricts this client to the authenticated account that created it.
  void useSession(String host, int employeeId) {
    _dio.options.baseUrl = '$host$kApiPrefix';
    if (employeeId > 0) {
      _dio.options.extra[AuthInterceptor.expectedEmployeeKey] = employeeId;
    }
  }

  void close() {
    _dio.close(force: true);
    _refreshDio.close(force: true);
  }
}
