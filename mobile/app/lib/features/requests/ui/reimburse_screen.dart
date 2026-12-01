import 'dart:typed_data';

import 'package:flutter/material.dart';
import 'package:flutter_riverpod/flutter_riverpod.dart';
import 'package:go_router/go_router.dart';
import 'package:intl/intl.dart';

import '../../../core/api/api_failure.dart';
import '../../../core/auth/session.dart';
import '../../../core/theme/tokens.dart';
import '../../../shared/widgets/app_button.dart';
import '../../../shared/widgets/app_card.dart';
import '../../../shared/widgets/app_primitives.dart';
import '../../../shared/widgets/app_top_bar.dart';
import '../../../shared/widgets/toast.dart';
import '../../punch/ui/punch_camera_screen.dart';
import '../data/request_models.dart';
import '../data/requests_api.dart';

/// Submit an expense with a readable receipt photo.
class ReimburseScreen extends ConsumerStatefulWidget {
  const ReimburseScreen({super.key});

  @override
  ConsumerState<ReimburseScreen> createState() => _ReimburseScreenState();
}

class _ReimburseScreenState extends ConsumerState<ReimburseScreen> {
  final _title = TextEditingController();
  final _amount = TextEditingController();
  DateTime _incurredOn = DateTime.now();

  bool _busy = false;
  String? _error;
  String? _titleError;
  String? _amountError;
  Uint8List? _receipt;
  String? _receiptError;

  @override
  void dispose() {
    _title.dispose();
    _amount.dispose();
    super.dispose();
  }

  Future<void> _pickDate() async {
    final picked = await showDatePicker(
      context: context,
      initialDate: _incurredOn,
      firstDate: DateTime.now().subtract(const Duration(days: 365)),
      lastDate: DateTime.now(),
    );
    if (mounted && picked != null) setState(() => _incurredOn = picked);
  }

  Future<void> _takeReceipt() async {
    FocusScope.of(context).unfocus();
    final image = await Navigator.of(context).push<Uint8List>(
      MaterialPageRoute(
        builder: (_) => const PunchCameraScreen(forReceipt: true),
      ),
    );
    if (mounted && image != null) {
      setState(() {
        _receipt = image;
        _receiptError = null;
      });
    }
  }

  Future<void> _submit() async {
    setState(() {
      _error = null;
      _titleError = null;
      _amountError = null;
      _receiptError = null;
    });

    final session = ref.read(sessionProvider);
    if (session == null) return;

    final title = _title.text.trim();
    if (title.isEmpty) {
      setState(() => _titleError = 'Say what this is for.');
      return;
    }
    final amount = parseExpenseAmount(
      _amount.text,
      Localizations.localeOf(context).toLanguageTag(),
    );
    if (amount == null) {
      setState(() => _amountError = 'Enter a valid amount greater than zero.');
      return;
    }
    final receipt = _receipt;
    if (receipt == null) {
      setState(() => _receiptError = 'Take a photo of the receipt.');
      return;
    }

    setState(() => _busy = true);
    try {
      await ref
          .read(requestsApiProvider)
          .submitReimbursement(
            ReimbursementDraft(
              title: title,
              amount: amount,
              incurredOn: _incurredOn,
            ),
            session.user.id,
            receipt: receipt,
          );
      ref.invalidate(requestInboxProvider);
      ref.read(toastProvider.notifier).show('Reimbursement claim submitted');
      if (mounted) context.pop(true);
    } on ApiFailure catch (failure) {
      if (mounted) setState(() => _error = failure.message);
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.bg,
      body: Column(
        children: [
          AppTopBar(title: 'Reimbursement claim', onBack: () => context.pop()),
          Expanded(
            child: ListView(
              keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
              padding: const EdgeInsets.fromLTRB(
                AppSpace.screen,
                AppSpace.x6,
                AppSpace.screen,
                AppSpace.scrollBottom,
              ),
              children: [
                if (_error != null) ...[
                  _ErrorBanner(message: _error!),
                  const SizedBox(height: AppSpace.x14),
                ],

                AppCard(
                  borderColor: _titleError == null
                      ? AppColors.cardBorder
                      : AppColors.danger,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const EyebrowLabel('What is it for'),
                      TextField(
                        controller: _title,
                        style: AppText.body.copyWith(fontSize: 14),
                        decoration: const InputDecoration(
                          isDense: true,
                          border: InputBorder.none,
                          contentPadding: EdgeInsets.only(top: 8),
                          hintText: 'Client dinner, taxi, supplies…',
                        ),
                      ),
                    ],
                  ),
                ),
                if (_titleError != null) ...[
                  const SizedBox(height: AppSpace.x6),
                  Text(
                    _titleError!,
                    style: AppText.meta.copyWith(color: AppColors.danger),
                  ),
                ],

                const SizedBox(height: AppSpace.x14),
                AppCard(
                  borderColor: _amountError == null
                      ? AppColors.cardBorder
                      : AppColors.danger,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const EyebrowLabel('Amount'),
                      const SizedBox(height: AppSpace.x6),
                      TextField(
                        controller: _amount,
                        keyboardType: const TextInputType.numberWithOptions(
                          decimal: true,
                        ),
                        style: AppText.statValue.copyWith(fontSize: 22),
                        decoration: const InputDecoration(
                          isDense: true,
                          border: InputBorder.none,
                          hintText: '0',
                        ),
                      ),
                    ],
                  ),
                ),
                if (_amountError != null) ...[
                  const SizedBox(height: AppSpace.x6),
                  Text(
                    _amountError!,
                    style: AppText.meta.copyWith(color: AppColors.danger),
                  ),
                ],

                const SizedBox(height: AppSpace.x14),
                AppCard(
                  onTap: _pickDate,
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const EyebrowLabel('Date incurred'),
                      const SizedBox(height: AppSpace.x6),
                      Text(
                        DateFormat('EEE d MMM yyyy').format(_incurredOn),
                        style: AppText.cardTitle.copyWith(
                          fontSize: 14,
                          color: AppColors.brandStrong,
                        ),
                      ),
                    ],
                  ),
                ),

                const SizedBox(height: AppSpace.x20),
                AppCard(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      const EyebrowLabel('Receipt photo'),
                      if (_receipt case final image?) ...[
                        const SizedBox(height: AppSpace.x8),
                        Image.memory(
                          image,
                          height: 112,
                          semanticLabel: 'Attached receipt',
                        ),
                      ],
                      TextButton.icon(
                        onPressed: _busy ? null : _takeReceipt,
                        icon: const Icon(Icons.camera_alt_outlined),
                        label: Text(
                          _receipt == null
                              ? 'Take receipt photo'
                              : 'Retake receipt photo',
                        ),
                      ),
                      if (_receiptError case final failure?)
                        Text(
                          failure,
                          style: AppText.meta.copyWith(color: AppColors.danger),
                        ),
                    ],
                  ),
                ),
                const SizedBox(height: AppSpace.x14),
                AppButton(
                  label: _busy ? 'Submitting…' : 'Submit claim',
                  onPressed: _busy ? null : _submit,
                ),
              ],
            ),
          ),
        ],
      ),
    );
  }
}

class _ErrorBanner extends StatelessWidget {
  const _ErrorBanner({required this.message});

  final String message;

  @override
  Widget build(BuildContext context) {
    return Semantics(
      liveRegion: true,
      child: Container(
        width: double.infinity,
        padding: const EdgeInsets.all(AppSpace.x12),
        decoration: BoxDecoration(
          color: AppColors.dangerBg,
          borderRadius: BorderRadius.circular(AppRadii.tile),
          border: Border.all(color: AppColors.dangerBorder),
        ),
        child: Text(
          message,
          style: AppText.body.copyWith(color: AppColors.danger),
        ),
      ),
    );
  }
}
