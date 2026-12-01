import 'dart:typed_data';

import 'package:dio/dio.dart';
import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:intl/date_symbol_data_local.dart';
import 'package:klockin/core/api/api_failure.dart';
import 'package:klockin/features/attendance/data/attendance_api.dart';
import 'package:klockin/features/leave/data/leave_api.dart';
import 'package:klockin/features/payroll/data/payroll_api.dart';
import 'package:klockin/features/payroll/data/payroll_models.dart';
import 'package:klockin/features/requests/data/request_models.dart';
import 'package:klockin/features/requests/data/requests_api.dart';
import 'package:klockin/features/requests/ui/reimburse_screen.dart';
import 'package:klockin/features/requests/ui/requests_screen.dart';

Dio client(Object? Function(RequestOptions) respond) => Dio()
  ..interceptors.add(
    InterceptorsWrapper(
      onRequest: (request, handler) {
        final body = respond(request);
        if (body is ApiFailure) {
          handler.reject(DioException(requestOptions: request, error: body));
        } else {
          handler.resolve(
            Response<dynamic>(
              requestOptions: request,
              statusCode: 200,
              data: body,
            ),
          );
        }
      },
    ),
  );

Map<String, Object?> page(List<Object> rows, {bool more = false}) => {
  'results': rows,
  'next': more ? 'https://irrelevant.example/elsewhere?page=2' : null,
};

void main() {
  test('attendance discovers an older month from subsequent pages', () async {
    await initializeDateFormatting('en');
    final visited = <int>[];
    final api = AttendanceApi(
      client((request) {
        if (request.path == '/attendance/attendance-hour-account/') {
          return page([]);
        }
        if (request.path == '/attendance/late-come-early-out-view/') return [];
        expect(request.path, '/attendance/my-attendance/');
        final number = request.queryParameters['page'] as int;
        visited.add(number);
        return page([
          {
            'id': number,
            'attendance_date': number == 1 ? '2026-11-03' : '2026-09-03',
          },
        ], more: number == 1);
      }),
    );
    final overview = await api.fetchOverview(
      employeeId: 1,
      month: DateTime(2026, 9),
    );
    expect(visited, [1, 2]);
    expect(overview.availableMonths, contains(DateTime(2026, 9)));
    expect(overview.daysInMonth.single.id, 2);
  });

  test('leave and payslip history include rows from later pages', () async {
    final dio = client((request) {
      final n = request.queryParameters['page'] as int;
      return switch (request.path) {
        '/leave/available-leave/' || '/leave/holiday/' => [],
        '/leave/user-request/' => page([
          {
            'id': n,
            'leave_type_id': {'id': 2, 'name': 'Annual'},
            'start_date': '2026-11-20',
            'end_date': '2026-11-20',
          },
        ], more: n == 1),
        '/payroll/payslip/' => page([
          {
            'id': n,
            'start_date': '2026-10-01',
            'end_date': n == 1 ? '2026-11-30' : '2026-10-31',
          },
        ], more: n == 1),
        _ => throw StateError('Unexpected request'),
      };
    });
    final leave = await LeaveApi(dio).fetchOverview();
    expect(leave.requests.map((item) => item.id), [1, 2]);
    final payslips = await PayrollApi(dio).fetchPayslips();
    expect(payslips.map((item) => item.id), [1, 2]);
  });

  test('requests keep earlier pages and identify incomplete sources', () async {
    final dio = client((request) {
      if (request.path != '/base/shift-requests/') return [];
      if (request.queryParameters['page'] == 2) return const ApiNetwork();
      return page([
        {'id': 87, 'shift_name': 'Day shift', 'requested_date': '2026-11-20'},
      ], more: true);
    });
    final inbox = await RequestsApi(dio).fetchInbox();
    expect(inbox.incompleteSources, [RequestKind.shift]);
    expect(inbox.requests.single.title, 'Day shift');
  });

  test('total request outage surfaces the network error', () async {
    await expectLater(
      RequestsApi(client((_) => const ApiNetwork())).fetchInbox(),
      throwsA(isA<ApiNetwork>()),
    );
  });

  testWidgets('partial requests show a retry and suppress misleading counts', (
    tester,
  ) async {
    var loads = 0;
    await tester.pumpWidget(
      ProviderScope(
        overrides: [
          requestInboxProvider.overrideWith((ref) async {
            loads++;
            return loads == 1
                ? const RequestInbox(
                    requests: [],
                    incompleteSources: [RequestKind.reimbursement],
                  )
                : RequestInbox.empty;
          }),
        ],
        child: const MaterialApp(home: RequestsScreen()),
      ),
    );
    await tester.pumpAndSettle();
    expect(find.text('Some requests could not load'), findsOneWidget);
    expect(find.text('Reimbursement'), findsOneWidget);
    expect(find.text('All 0'), findsNothing);
    await tester.tap(find.text('Retry'));
    await tester.pumpAndSettle();
    expect(find.text('All 0'), findsOneWidget);
    expect(loads, 2);
  });

  testWidgets('reimbursement fits a narrow viewport at enlarged text', (
    tester,
  ) async {
    tester.view.physicalSize = const Size(320, 800);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);

    for (final scale in [1.3, 2.0, 3.0]) {
      await tester.pumpWidget(
        ProviderScope(
          child: MaterialApp(
            builder: (context, child) => MediaQuery(
              data: MediaQuery.of(
                context,
              ).copyWith(textScaler: TextScaler.linear(scale)),
              child: child!,
            ),
            home: const ReimburseScreen(),
          ),
        ),
      );
      await tester.scrollUntilVisible(
        find.text('DATE INCURRED'),
        150,
        scrollable: find
            .descendant(
              of: find.byType(ListView),
              matching: find.byType(Scrollable),
            )
            .first,
      );
      await tester.pump();
      expect(tester.takeException(), isNull);
    }
  });

  test('reimbursement accepts finite positive localized amounts', () {
    expect(parseExpenseAmount('1,234.50', 'en-US'), 1234.5);
    expect(parseExpenseAmount('12,50', 'en-US'), 12.5);
    expect(parseExpenseAmount('1.234,50', 'de-DE'), 1234.5);
    for (final raw in ['NaN', 'Infinity', '1e3', '1,2,3', '0', '-25']) {
      expect(parseExpenseAmount(raw, 'en-US'), isNull, reason: raw);
    }
  });

  test('payslip cents carry into the next whole amount', () {
    expect(const Money(1234.995).formatted, '1,235');
    expect(const Money(1.005).formatted, '1.01');
    expect(const Money(1234.999).formatted, '1,235');
    expect(const Money(-1234.999).formatted, '-1,235');
  });

  test('reimbursement uploads a receipt and claim fields together', () async {
    final api = RequestsApi(
      client((request) {
        expect(request.method, 'POST');
        expect(request.path, '/payroll/reimbusement/');
        final body = request.data as FormData;
        expect(Map.fromEntries(body.fields)['title'], 'Parking');
        expect(Map.fromEntries(body.fields)['employee_id'], '42');
        expect(body.files.single.key, 'attachment');
        expect(body.files.single.value.filename, 'receipt.jpg');
        expect(body.files.single.value.length, 3);
        return {};
      }),
    );
    await api.submitReimbursement(
      ReimbursementDraft(
        title: 'Parking',
        amount: 18.50,
        incurredOn: DateTime(2026, 11, 29),
      ),
      42,
      receipt: Uint8List.fromList([1, 2, 3]),
    );
  });
}
