import 'dart:io';
import 'package:flutter/material.dart';
import 'package:personal_ai_assistant_apps/theme/hud_theme.dart';
import 'package:personal_ai_assistant_apps/widgets/hud/hud_panel.dart';
import 'package:personal_ai_assistant_apps/services/api_service.dart';

class DeviceSyncDialog extends StatefulWidget {
  final VoidCallback onSyncCompleted;

  const DeviceSyncDialog({super.key, required this.onSyncCompleted});

  @override
  State<DeviceSyncDialog> createState() => _DeviceSyncDialogState();
}

class _DeviceSyncDialogState extends State<DeviceSyncDialog> {
  late TextEditingController _urlController;
  final TextEditingController _pinController = TextEditingController();

  bool _isTestingConnection = false;
  String? _connectionStatusMessage;
  bool _isConnectionSuccess = false;

  // Pairing state
  bool _isLoadingPairing = false;
  String? _activeSessionId;
  String? _generatedPin;
  String? _pairingMessage;
  bool _isPairingSuccess = false;
  List<Map<String, dynamic>> _pairedDevices = [];

  @override
  void initState() {
    super.initState();
    _urlController = TextEditingController(text: apiService.gatewayBaseUrl);
    _loadPairedDevices();
  }

  @override
  void dispose() {
    _urlController.dispose();
    _pinController.dispose();
    super.dispose();
  }

  Future<void> _loadPairedDevices() async {
    final devices = await apiService.getPairedDevices();
    if (mounted) {
      setState(() => _pairedDevices = devices);
    }
  }

  Future<void> _testConnection() async {
    setState(() {
      _isTestingConnection = true;
      _connectionStatusMessage = null;
    });

    apiService.setGatewayUrl(_urlController.text);
    final stopwatch = Stopwatch()..start();
    final ok = await apiService.checkHealth();
    stopwatch.stop();

    if (!mounted) return;
    setState(() {
      _isTestingConnection = false;
      _isConnectionSuccess = ok;
      if (ok) {
        _connectionStatusMessage = 'Connected! Latency: ${stopwatch.elapsedMilliseconds} ms';
      } else {
        _connectionStatusMessage = 'Could not reach Gateway at ${_urlController.text}. Ensure scripts/run_local.py is running on PC.';
      }
    });

    if (ok) {
      widget.onSyncCompleted();
      final paired = await apiService.autoPair();
      await _loadPairedDevices();
      if (mounted) {
        setState(() {
          _isPairingSuccess = paired;
          if (paired) {
            _pairingMessage = 'Success! Phone is automatically paired & synced with Laptop.';
          }
        });
      }
    }
  }

  Future<void> _autoPairDevice() async {
    setState(() {
      _isLoadingPairing = true;
      _pairingMessage = null;
    });

    apiService.setGatewayUrl(_urlController.text);
    final ok = await apiService.checkHealth();
    if (ok) {
      setState(() {
        _isConnectionSuccess = true;
        _connectionStatusMessage = 'Connected to ${_urlController.text}';
      });
    }

    final success = await apiService.autoPair(
      deviceId: 'android_companion_phone',
      deviceName: 'Android Phone',
      deviceType: 'android',
    );

    if (!mounted) return;
    setState(() {
      _isLoadingPairing = false;
      _isPairingSuccess = success;
      if (success) {
        _pairingMessage = 'Success! Phone is automatically paired & synced with Laptop.';
      } else {
        _pairingMessage = 'Auto-pair failed. Check that backend is running on your laptop at ${_urlController.text}.';
      }
    });

    if (success) {
      widget.onSyncCompleted();
      await _loadPairedDevices();
    }
  }

  Future<void> _generatePin() async {
    setState(() {
      _isLoadingPairing = true;
      _pairingMessage = null;
    });

    final res = await apiService.initiatePairing(
      deviceId: 'android_companion_phone',
      deviceName: 'Android Phone',
      deviceType: 'android',
    );

    if (!mounted) return;
    setState(() {
      _isLoadingPairing = false;
      if (res != null && res['pin_code'] != null) {
        _activeSessionId = res['pairing_session_id'] as String?;
        _generatedPin = res['pin_code'] as String?;
        _isPairingSuccess = true;
        _pairingMessage = 'PIN generated! Enter this 6-digit code on your phone:';
      } else {
        _pairingMessage = 'Failed to generate PIN. Check connection to Gateway.';
        _isPairingSuccess = false;
      }
    });
  }

  Future<void> _confirmPin() async {
    final pin = _pinController.text.trim();
    if (pin.length != 6) {
      setState(() {
        _pairingMessage = 'Enter the 6 digits of the PIN.';
        _isPairingSuccess = false;
      });
      return;
    }

    setState(() {
      _isLoadingPairing = true;
      _pairingMessage = null;
    });

    final success = await apiService.confirmPairing(
      pairingSessionId: _activeSessionId ?? 'session_default',
      pinCode: pin,
      deviceId: 'android_companion_phone',
    );

    if (!mounted) return;
    setState(() {
      _isLoadingPairing = false;
      _isPairingSuccess = success;
      if (success) {
        _pairingMessage = 'The phone is paired with your PC.';
        _pinController.clear();
      } else {
        _pairingMessage = 'Pairing did not work. Check that the PIN is the one on your PC.';
      }
    });

    if (success) {
      widget.onSyncCompleted();
      _loadPairedDevices();
    }
  }

  @override
  Widget build(BuildContext context) {
    final isAndroid = Platform.isAndroid;

    return Dialog(
      child: Container(
        padding: const EdgeInsets.all(24),
        constraints: const BoxConstraints(maxWidth: 520, maxHeight: 680),
        child: SingleChildScrollView(
          child: Column(
            mainAxisSize: MainAxisSize.min,
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              // Header
              Row(
                children: [
                  const Icon(Icons.sync_alt, color: HudColors.teal, size: 28),
                  const SizedBox(width: 12),
                  const Expanded(
                    child: Text(
                      'Connect your devices',
                      style: TextStyle(
                        fontSize: 18,
                        fontWeight: FontWeight.w600,
                        color: HudColors.text,
                      ),
                    ),
                  ),
                  IconButton(
                    tooltip: 'Close',
                    icon: const Icon(Icons.close, color: HudColors.textDim),
                    onPressed: () => Navigator.of(context).pop(),
                  ),
                ],
              ),
              const SizedBox(height: 6),
              Text(
                'Use the same chat, approvals and reminders on your phone and PC.',
                style: HudText.dim,
              ),
              const Divider(height: 32),

              // Section 1: Gateway URL Configuration
              const Text(
                'Server address',
                style: HudText.section,
              ),
              const SizedBox(height: 8),
              Row(
                children: [
                  Expanded(
                    child: TextField(
                      controller: _urlController,
                      style: const TextStyle(color: HudColors.text, fontSize: 14),
                      decoration: InputDecoration(
                        hintText: 'http://192.168.1.102:8000',
                      ),
                    ),
                  ),
                  const SizedBox(width: 8),
                  ElevatedButton(
                    onPressed: _isTestingConnection ? null : _testConnection,
                    child: _isTestingConnection
                        ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                        : const Text('Connect'),
                  ),
                ],
              ),
              const SizedBox(height: 8),

              // Quick IP chips
              Wrap(
                spacing: 8,
                runSpacing: 4,
                children: [
                  ActionChip(
                    label: const Text('Wi-Fi'),
                    onPressed: () {
                      _urlController.text = 'http://192.168.1.102:8000';
                      _testConnection();
                    },
                  ),
                  ActionChip(
                    label: const Text('This PC'),
                    onPressed: () {
                      _urlController.text = 'http://127.0.0.1:8000';
                      _testConnection();
                    },
                  ),
                  ActionChip(
                    label: const Text('Emulator'),
                    onPressed: () {
                      _urlController.text = 'http://10.0.2.2:8000';
                      _testConnection();
                    },
                  ),
                ],
              ),

              if (_connectionStatusMessage != null) ...[
                const SizedBox(height: 8),
                Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: _isConnectionSuccess
                        ? HudColors.teal.withValues(alpha: 0.15)
                        : HudColors.red.withValues(alpha: 0.15),
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(
                      color: _isConnectionSuccess ? HudColors.teal : HudColors.red,
                      width: 0.5,
                    ),
                  ),
                  child: Row(
                    children: [
                      Icon(
                        _isConnectionSuccess ? Icons.check_circle : Icons.error_outline,
                        color: _isConnectionSuccess ? HudColors.teal : HudColors.red,
                        size: 16,
                      ),
                      const SizedBox(width: 8),
                      Expanded(
                        child: Text(
                          _connectionStatusMessage!,
                          style: TextStyle(
                            color: _isConnectionSuccess ? HudColors.teal : HudColors.red,
                            fontSize: 12,
                          ),
                        ),
                      ),
                    ],
                  ),
                ),
              ],

              const Divider(height: 32),

              // Section 2: Device Pairing & PIN Handshake
              Text(
                isAndroid ? 'Pair with your PC' : 'Pair your phone',
                style: HudText.section,
              ),
              const SizedBox(height: 8),

              if (!isAndroid) ...[
                // Windows Workstation UI: Generate 6-Digit PIN
                Text(
                  'Make a PIN here and enter it on your phone.',
                  style: HudText.dim,
                ),
                const SizedBox(height: 12),
                if (_generatedPin == null)
                  ElevatedButton.icon(
                    onPressed: _isLoadingPairing ? null : _generatePin,
                    icon: const Icon(Icons.pin),
                    label: _isLoadingPairing
                        ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                        : const Text('Make a PIN'),
                  )
                else ...[
                  Container(
                    padding: const EdgeInsets.symmetric(vertical: 14, horizontal: 20),
                    decoration: BoxDecoration(
                      color: HudColors.teal.withValues(alpha: 0.1),
                      borderRadius: BorderRadius.circular(8),
                      border: Border.all(color: HudColors.teal, width: 1.5),
                    ),
                    child: Center(
                      child: Text(
                        _generatedPin!,
                        style: const TextStyle(
                          fontSize: 32,
                          fontWeight: FontWeight.w600,
                          color: HudColors.teal,
                        ),
                      ),
                    ),
                  ),
                  const SizedBox(height: 8),
                  Text(
                    'Open the app on your phone, tap Connect and enter this PIN.',
                    style: const TextStyle(color: HudColors.textDim, fontSize: 12),
                  ),
                ],
              ] else ...[
                // Android Phone UI: Auto-pair button and PIN entry
                SizedBox(
                  width: double.infinity,
                  child: ElevatedButton.icon(
                    onPressed: _isLoadingPairing ? null : _autoPairDevice,
                    icon: const Icon(Icons.bolt),
                    label: _isLoadingPairing
                        ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                        : const Text('Pair now'),
                  ),
                ),
                const SizedBox(height: 16),
                Row(
                  children: [
                    const Expanded(child: Divider()),
                    Padding(
                      padding: const EdgeInsets.symmetric(horizontal: 10),
                      child: Text('or use a PIN', style: const TextStyle(color: HudColors.textDim, fontSize: 12, fontWeight: FontWeight.w600)),
                    ),
                    const Expanded(child: Divider()),
                  ],
                ),
                const SizedBox(height: 12),
                Text(
                  'Enter the 6-digit PIN shown on your PC.',
                  style: HudText.dim,
                ),
                const SizedBox(height: 10),
                Row(
                  children: [
                    Expanded(
                      child: TextField(
                        controller: _pinController,
                        keyboardType: TextInputType.number,
                        maxLength: 6,
                        style: const TextStyle(
                          fontSize: 20,
                          fontWeight: FontWeight.w600,
                          color: HudColors.teal,
                        ),
                        decoration: InputDecoration(
                          counterText: '',
                          hintText: '123456',
                        ),
                      ),
                    ),
                    const SizedBox(width: 8),
                    ElevatedButton(
                      onPressed: _isLoadingPairing ? null : _confirmPin,
                      child: _isLoadingPairing
                          ? const SizedBox(width: 16, height: 16, child: CircularProgressIndicator(strokeWidth: 2))
                          : const Text('Pair'),
                    ),
                  ],
                ),
              ],

              if (_pairingMessage != null) ...[
                const SizedBox(height: 10),
                Text(
                  _pairingMessage!,
                  style: TextStyle(
                    color: _isPairingSuccess ? HudColors.teal : HudColors.red,
                    fontSize: 12,
                    fontWeight: FontWeight.w600,
                  ),
                ),
              ],

              // Paired devices list
              if (_pairedDevices.isNotEmpty) ...[
                const SizedBox(height: 16),
                const Text(
                  'Paired devices',
                  style: HudText.section,
                ),
                const SizedBox(height: 6),
                ..._pairedDevices.map((d) => Container(
                      margin: const EdgeInsets.symmetric(vertical: 4),
                      padding: const EdgeInsets.all(10),
                      decoration: BoxDecoration(
                        color: HudColors.lineSoft,
                        borderRadius: BorderRadius.circular(8),
                      ),
                      child: Row(
                        children: [
                          Icon(
                            d['device_type'] == 'android' ? Icons.phone_android : Icons.computer,
                            color: HudColors.teal,
                            size: 18,
                          ),
                          const SizedBox(width: 8),
                          Expanded(
                            child: Text(
                              d['device_name'] ?? d['device_id'] ?? 'Device',
                              style: const TextStyle(color: HudColors.text, fontSize: 13),
                            ),
                          ),
                          const HudBadge('Paired', color: HudColors.green),
                        ],
                      ),
                    )),
              ],

              const SizedBox(height: 20),
              SizedBox(
                width: double.infinity,
                child: FilledButton.icon(
                  onPressed: () {
                    widget.onSyncCompleted();
                    Navigator.of(context).pop();
                  },
                  icon: const Icon(Icons.done),
                  label: const Text('Done'),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}
