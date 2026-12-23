import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:personal_ai_assistant_apps/widgets/screen_companion_overlay.dart';

void main() {
  test('Control and Preview are the names of the two main modes', () {
    expect(ComputerUseModeUi.drive.label, 'Control');
    expect(ComputerUseModeUi.dryRun.label, 'Preview');
  });

  testWidgets('Allow and Deny answer the action that is waiting', (tester) async {
    tester.view.physicalSize = const Size(1400, 500);
    tester.view.devicePixelRatio = 1;
    addTearDown(tester.view.reset);
    final answers = <String>[];

    await tester.pumpWidget(
      MaterialApp(
        home: Scaffold(
          body: ScreenCompanionOverlay(
            mode: ComputerUseModeUi.drive,
            status: 'Paused',
            screenWatchEnabled: true,
            steps: [
              ScreenCompanionStep(
                id: 's1',
                event: 'safety_confirm_required',
                label: 'Allow: press keys alt + f4?',
                requiresConfirmation: true,
                confirmId: 'confirm_1',
              ),
            ],
            onStopPanic: () {},
            onModeChanged: (_) {},
            onConfirmStep: (step) => answers.add('allow ${step.confirmId}'),
            onDenyStep: (step) => answers.add('deny ${step.confirmId}'),
          ),
        ),
      ),
    );

    await tester.tap(find.text('Allow'));
    await tester.tap(find.text('Deny'));
    expect(answers, ['allow confirm_1', 'deny confirm_1']);
  });
}
