import 'package:dio/dio.dart';

import 'api_failure.dart';

/// Follows DRF page numbers through the same authenticated route.
///
/// Some list routes return a bare array. For paginated responses, use the
/// server's continuation as a signal without sending credentials to its URL.
Stream<List<T>> apiPages<T>(
  Dio dio,
  String path,
  T? Function(Object?) parse, {
  int pageSize = 100,
  Map<String, Object?> queryParameters = const {},
}) async* {
  for (var page = 1; ; page++) {
    final response = await dio.get<dynamic>(
      path,
      queryParameters: {
        ...queryParameters,
        'page': page,
        'page_size': pageSize,
      },
    );
    final body = response.data;
    final rows = body is Map ? body['results'] : body;
    if (rows is! List) {
      throw const ApiIncompatibleServer('The server returned an invalid list.');
    }
    yield rows.map(parse).whereType<T>().toList();
    final next = body is Map ? body['next'] : null;
    if (next == null) break;
    final nextPage = next is String
        ? Uri.tryParse(next)?.queryParameters['page']
        : null;
    if (rows.isEmpty || nextPage != '${page + 1}') {
      throw const ApiIncompatibleServer(
        'The server could not continue loading this list.',
      );
    }
  }
}

Future<List<T>> allApiPages<T>(
  Dio dio,
  String path,
  T? Function(Object?) parse, {
  int pageSize = 100,
  Map<String, Object?> queryParameters = const {},
}) async {
  final results = <T>[];
  await for (final page in apiPages(
    dio,
    path,
    parse,
    pageSize: pageSize,
    queryParameters: queryParameters,
  )) {
    results.addAll(page);
  }
  return results;
}
