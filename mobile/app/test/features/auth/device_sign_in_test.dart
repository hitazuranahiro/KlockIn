import 'dart:convert';
import 'dart:io';
import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:klockin/core/api/api_client.dart';
import 'package:klockin/core/api/api_failure.dart';
import 'package:klockin/core/api/auth_interceptor.dart';
import 'package:klockin/core/auth/profile_store.dart';
import 'package:klockin/core/auth/session.dart';
import 'package:klockin/core/auth/session_lock.dart';
import 'package:klockin/core/auth/token_store.dart';
import 'package:klockin/features/auth/data/auth_api.dart';
import 'package:klockin/features/payroll/data/payroll_api.dart';
import 'package:klockin/features/punch/data/location_service.dart';
import 'package:klockin/features/punch/data/punch_controller.dart';
import 'package:klockin/features/punch/data/punch_device.dart';
import 'package:klockin/features/punch/data/punch_queue.dart';
import 'package:klockin/features/punch/data/punch_sync.dart';
import 'package:sqflite_common_ffi/sqflite_ffi.dart';

import '../../support/punch_evidence.dart';

const _host = 'https://time.example';
const _deviceId = 'test-installation-id';

class _Device extends PunchDevice {
  int reads = 0;

  @override
  bool get supportsBinding => true;

  @override
  Future<String> read() async {
    reads++;
    return _deviceId;
  }
}

class _Tokens implements TokenStore {
  StoredSession? session;
  bool failWrites = false;

  @override
  Future<StoredSession?> read() async => session;

  @override
  Future<void> write(StoredSession session) async {
    if (!failWrites) this.session = session;
  }

  @override
  Future<void> clear() async {
    session = null;
  }
}

class _Profiles implements ProfileStore {
  StoredProfile? profile;

  @override
  Future<StoredProfile?> read() async => profile;

  @override
  Future<void> write(StoredProfile profile) async {
    this.profile = profile;
  }

  @override
  Future<void> clear() async {
    profile = null;
  }
}

class _PunchRecorder extends PunchSync {
  _PunchRecorder(Ref ref) : super(ref);

  QueuedPunch? punch;

  @override
  Future<PunchReceipt> record(Session session, QueuedPunch punch) async {
    this.punch = punch;
    return const PunchReceipt(PunchSyncState.pending);
  }
}

class _LoginServer implements HttpClientAdapter {
  _LoginServer({this.base = _host});

  final String base;
  Map<String, dynamic>? loginBody;
  bool differentDevice = false;
  bool noCompany = false;
  int employeeId = 4;
  String role = 'employee';

  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    if (options.uri.toString() == '$base/health/') {
      return _response(200, {
        'status': 'ok',
        'product': 'klockin',
        'mobile_api_contract': 2,
      });
    }
    expect(options.uri.toString(), '$base/api/v1/auth/login/');
    loginBody =
        jsonDecode(await utf8.decoder.bind(requestStream!).join())
            as Map<String, dynamic>;
    return differentDevice
        ? _response(403, {
            'code': 'device_mismatch',
            'detail': 'This account is already linked to another device.',
          })
        : _response(200, {
            'access': 'test-access-$employeeId',
            'refresh': 'test-refresh-$employeeId',
            'employee': {'id': employeeId, 'full_name': 'Account $employeeId'},
            'company_id': noCompany ? null : 42,
            'capabilities': {
              'role': role,
              'permissions': {'attendance': true},
            },
          });
  }

  ResponseBody _response(int status, Map<String, dynamic> body) =>
      ResponseBody.fromString(
        jsonEncode(body),
        status,
        headers: {
          Headers.contentTypeHeader: [Headers.jsonContentType],
        },
      );
}

class _PayslipsServer implements HttpClientAdapter {
  @override
  void close({bool force = false}) {}

  @override
  Future<ResponseBody> fetch(
    RequestOptions options,
    Stream<List<int>>? requestStream,
    Future<void>? cancelFuture,
  ) async {
    expect(options.uri.origin, _host);
    expect(options.uri.path, '/api/v1/payroll/payslip/');
    expect(options.queryParameters['page'], 1);
    final token = options.headers['Authorization'] as String;
    final employeeId = int.parse(token.split('-').last);
    return ResponseBody.fromString(
      jsonEncode({
        'results': [
          {
            'id': employeeId,
            'start_date': '2026-11-01',
            'end_date': '2026-11-30',
          },
        ],
      }),
      200,
      headers: {
        Headers.contentTypeHeader: [Headers.jsonContentType],
      },
    );
  }
}

ProviderContainer _sessionContainer(_LoginServer server, _Tokens tokens) =>
    ProviderContainer(
      overrides: [
        authApiProvider.overrideWithValue(
          AuthApi(
            ApiClient(
              tokenStore: tokens,
              onSessionLost: () {},
              dio: Dio()..httpClientAdapter = server,
            ),
          ),
        ),
        tokenStoreProvider.overrideWithValue(tokens),
        sessionLockProvider.overrideWithValue(MemorySessionLock()),
        profileStoreProvider.overrideWithValue(_Profiles()),
        punchDeviceProvider.overrideWithValue(_Device()),
      ],
    );

void main() {
  test(
    'default sign-in providers reach the server before a session exists',
    () async {
      final host = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
      addTearDown(() => host.close(force: true));
      final requests = <String>[];
      Map<String, dynamic>? login;
      host.listen((request) async {
        requests.add('${request.method} ${request.uri.path}');
        request.response.headers.contentType = ContentType.json;
        switch (request.uri.path) {
          case '/health/':
            request.response.write(
              jsonEncode({
                'status': 'ok',
                'product': 'klockin',
                'mobile_api_contract': 2,
              }),
            );
          case '/api/v1/auth/login/':
            login =
                jsonDecode(await utf8.decoder.bind(request).join())
                    as Map<String, dynamic>;
            request.response.write(
              jsonEncode({
                'access': 'test-access',
                'refresh': 'test-refresh',
                'company_id': 42,
                'employee': {'id': 4, 'full_name': 'Workspace Administrator'},
                'capabilities': {
                  'role': 'hrexec',
                  'permissions': {'edit_employee': true},
                },
              }),
            );
          default:
            request.response.statusCode = HttpStatus.notFound;
        }
        await request.response.close();
      });
      final container = ProviderContainer(
        overrides: [
          tokenStoreProvider.overrideWithValue(_Tokens()),
          sessionLockProvider.overrideWithValue(MemorySessionLock()),
          profileStoreProvider.overrideWithValue(_Profiles()),
          punchDeviceProvider.overrideWithValue(_Device()),
        ],
      );
      addTearDown(container.dispose);
      final address = 'http://127.0.0.1:${host.port}';

      await container
          .read(sessionProvider.notifier)
          .signIn(
            rawHost: address,
            username: 'workspace-admin',
            password: 'test-password',
          );

      expect(requests, ['GET /health/', 'POST /api/v1/auth/login/']);
      expect(login, {
        'username': 'workspace-admin',
        'password': 'test-password',
        'device_id': _deviceId,
      });
      expect(container.read(sessionProvider)?.capabilities.isHrExec, isTrue);
      expect(
        container.read(apiClientProvider).dio.options.baseUrl,
        '$address/api/v1',
      );
    },
  );

  test(
    'an earlier server with no company cannot create a fake session',
    () async {
      final server = _LoginServer()..noCompany = true;
      final tokens = _Tokens();
      final container = _sessionContainer(server, tokens);
      addTearDown(container.dispose);

      await expectLater(
        container
            .read(sessionProvider.notifier)
            .signIn(
              rawHost: _host,
              username: 'workspace-admin',
              password: 'test-password',
            ),
        throwsA(isA<ApiNoCompany>()),
      );
      expect(container.read(sessionProvider), isNull);
      expect(tokens.session, isNull);
    },
  );

  test('a secure storage write failure does not publish a session', () async {
    final tokens = _Tokens()..failWrites = true;
    final container = _sessionContainer(_LoginServer(), tokens);
    addTearDown(container.dispose);

    await expectLater(
      container
          .read(sessionProvider.notifier)
          .signIn(
            rawHost: _host,
            username: 'workspace-admin',
            password: 'test-password',
          ),
      throwsA(
        isA<ApiUnknown>().having(
          (failure) => failure.message,
          'message',
          contains('could not save your sign-in securely'),
        ),
      ),
    );
    expect(container.read(sessionProvider), isNull);
    expect(await container.read(profileStoreProvider).read(), isNull);
  });

  test(
    'switching accounts refreshes private API data and capabilities',
    () async {
      final server = _LoginServer()..role = 'hrexec';
      final tokens = _Tokens();
      final container = _sessionContainer(server, tokens);
      addTearDown(container.dispose);
      final session = container.read(sessionProvider.notifier);

      await session.signIn(
        rawHost: _host,
        username: 'workspace-admin',
        password: 'test-password',
      );
      expect(container.read(sessionProvider)?.capabilities.isHrExec, isTrue);
      final adminClient = container.read(apiClientProvider);
      adminClient.dio.httpClientAdapter = _PayslipsServer();
      final adminPayslips = await container.read(payslipsProvider.future);
      expect(adminPayslips.single.id, 4);

      await session.signOut();
      expect(tokens.session, isNull);
      expect(container.read(apiClientProvider).dio.options.baseUrl, isEmpty);
      server
        ..employeeId = 9
        ..role = 'employee';
      await session.signIn(
        rawHost: _host,
        employeeId: 'EMP-9',
        password: 'test-password',
      );
      expect(container.read(sessionProvider)?.capabilities.isHrExec, isFalse);
      final employeeClient = container.read(apiClientProvider);
      expect(employeeClient, isNot(same(adminClient)));
      employeeClient.dio.httpClientAdapter = _PayslipsServer();
      expect(container.read(payslipsProvider).asData, isNull);
      final employeePayslips = await container.read(payslipsProvider.future);
      expect(employeePayslips.single.id, 9);
    },
  );

  test(
    'restore keeps offline attendance scoped when the profile is missing',
    () async {
      final tokens = _Tokens()
        ..session = const StoredSession(
          host: _host,
          accessToken: 'test-access-4',
          refreshToken: 'test-refresh-4',
          employeeId: 4,
        );
      final container = _sessionContainer(_LoginServer(), tokens);
      addTearDown(container.dispose);
      final session = container.read(sessionProvider.notifier);

      await session.restore();
      expect(container.read(sessionProvider)?.user.id, 4);

      await session.restore(attendanceOnly: true);
      expect(container.read(sessionProvider)?.user.id, 4);
      final client = container.read(apiClientProvider);
      expect(client.dio.options.baseUrl, '$_host/api/v1');
      expect(client.dio.options.extra[AuthInterceptor.expectedEmployeeKey], 4);
    },
  );

  test('mobile sign-in and the first punch send the same device ID', () async {
    sqfliteFfiInit();
    final db = await SqlitePunchQueue.open(
      databaseFactoryFfi,
      inMemoryDatabasePath,
      testPunchCipher,
    );
    addTearDown(db.close);
    final server = _LoginServer();
    final device = _Device();
    final tokens = _Tokens();
    late _PunchRecorder recorder;
    final container = ProviderContainer(
      overrides: [
        authApiProvider.overrideWithValue(
          AuthApi(
            ApiClient(
              tokenStore: tokens,
              onSessionLost: () {},
              dio: Dio()..httpClientAdapter = server,
            ),
          ),
        ),
        tokenStoreProvider.overrideWithValue(tokens),
        sessionLockProvider.overrideWithValue(MemorySessionLock()),
        profileStoreProvider.overrideWithValue(_Profiles()),
        punchDeviceProvider.overrideWithValue(device),
        punchQueueProvider.overrideWithValue(
          SqlitePunchQueue(Future.value(db), testPunchCipher),
        ),
        punchSyncProvider.overrideWith((ref) => recorder = _PunchRecorder(ref)),
      ],
    );
    addTearDown(container.dispose);

    await container
        .read(sessionProvider.notifier)
        .signIn(
          rawHost: _host,
          username: 'employee',
          password: 'test-password',
        );
    expect(server.loginBody?['device_id'], _deviceId);
    expect(tokens.session?.employeeId, 4);

    await container
        .read(punchControllerProvider)
        .submit(
          const PunchPreparation(
            isClockingIn: true,
            coordinates: Coordinates(latitude: 14.5, longitude: 121),
          ),
          Uint8List(1),
        );
    expect(recorder.punch?.deviceId, _deviceId);
    expect(device.reads, 2);
  });

  test('legacy login can omit the ID and mismatch has its own error', () async {
    final server = _LoginServer();
    final api = AuthApi(
      ApiClient(
        tokenStore: _Tokens(),
        onSessionLost: () {},
        dio: Dio()..httpClientAdapter = server,
      ),
    );

    await api.signIn(
      host: _host,
      username: 'employee',
      password: 'test-password',
    );
    expect(server.loginBody!.containsKey('device_id'), isFalse);

    server.differentDevice = true;
    await expectLater(
      api.signIn(
        host: _host,
        username: 'employee',
        password: 'test-password',
        deviceId: _deviceId,
      ),
      throwsA(isA<ApiDeviceMismatch>()),
    );
  });
  test(
    'device probes and signs in by employee ID under the configured server path',
    () async {
      const base = 'https://time.example:8088/field';
      final server = _LoginServer(base: base);
      final api = AuthApi(
        ApiClient(
          tokenStore: _Tokens(),
          onSessionLost: () {},
          dio: Dio()..httpClientAdapter = server,
        ),
      );
      expect((await api.probe(base)).apiContract, 2);
      await api.signIn(
        host: base,
        employeeId: 'EMP-042',
        password: 'test-password',
        deviceId: _deviceId,
      );
      expect(server.loginBody, {
        'employee_id': 'EMP-042',
        'password': 'test-password',
        'device_id': _deviceId,
      });
    },
  );
}
