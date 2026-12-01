import 'package:dio/dio.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:klockin/core/api/api_failure.dart';
import 'package:klockin/features/approvals/data/approval_models.dart';
import 'package:klockin/features/approvals/data/approvals_api.dart';

void main() {
  for (final failedPage in [1, 2]) {
    test(
      'partial outage on page $failedPage keeps available approvals',
      () async {
        final dio = Dio()
          ..interceptors.add(
            InterceptorsWrapper(
              onRequest: (request, handler) {
                final isPendingLeave =
                    request.path == '/leave/request/' &&
                    request.queryParameters['status'] == 'requested';
                if (isPendingLeave &&
                    request.queryParameters['page'] == failedPage) {
                  handler.reject(
                    DioException(
                      requestOptions: request,
                      error: const ApiServer('Leave service unavailable'),
                      response: Response(
                        requestOptions: request,
                        statusCode: 503,
                      ),
                    ),
                  );
                  return;
                }
                final rows = <Map<String, dynamic>>[
                  if (isPendingLeave)
                    {
                      'id': 7,
                      'status': 'requested',
                      'employee_id': {'id': 4, 'full_name': 'QA Employee'},
                    },
                  if (request.path == '/attendance/attendance-request/')
                    {'id': 9, 'employee_id': 4},
                ];
                handler.resolve(
                  Response(
                    requestOptions: request,
                    data: {
                      'results': rows,
                      'next': isPendingLeave ? '/leave/request/?page=2' : null,
                    },
                  ),
                );
              },
            ),
          );
        addTearDown(dio.close);
        final inbox = await ApprovalsApi(dio).fetchInbox(selfId: 1);

        expect(inbox.unavailableKinds, {ApprovalKind.leave});
        expect(
          inbox.items.map((item) => item.key),
          unorderedEquals([if (failedPage == 2) 'leave-7', 'attendance-9']),
        );
      },
    );
  }

  test('a full outage surfaces an API error', () async {
    final dio = Dio()
      ..interceptors.add(
        InterceptorsWrapper(
          onRequest: (request, handler) {
            handler.reject(
              DioException(
                requestOptions: request,
                error: const ApiServer('Approvals unavailable'),
              ),
            );
          },
        ),
      );
    addTearDown(dio.close);

    await expectLater(
      ApprovalsApi(dio).fetchInbox(selfId: 1),
      throwsA(isA<ApiServer>()),
    );
  });
}
