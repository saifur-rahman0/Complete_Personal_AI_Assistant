import 'package:flutter/material.dart';

/// Colours of the HUD look. Every screen takes its colours from here, so the look can be changed in one place.
abstract final class HudColors {
  // Surfaces, from the back of the window to the front.
  static const background = Color(0xFF03080D);
  static const bar = Color(0xFF060E15);
  static const field = Color(0xFF07131C);
  static const panel = Color(0xFF0A1821);
  static const raised = Color(0xFF10242F);

  // Accents.
  static const teal = Color(0xFF2CE6D0);
  static const tealSoft = Color(0xFF8AF5E8);
  static const tealDeep = Color(0xFF0B7F78);
  static const sky = Color(0xFF4CB8FF);
  static const green = Color(0xFF4ADE5B);
  static const red = Color(0xFFFF3B55);
  static const amber = Color(0xFFFBBF24);
  static const steel = Color(0xFFAFC1CC);

  // Text.
  static const text = Color(0xFFE8F6F5);
  static const textDim = Color(0xFF8CA5AE);

  static const line = Color(0x4D2CE6D0);
  static const lineSoft = Color(0x1F8AF5E8);
}

/// Monospaced capitals used for headings, navigation and readouts.
abstract final class HudText {
  static const fontFamily = 'Cascadia Mono';
  static const fontFallback = ['Consolas', 'Courier New', 'monospace'];

  static TextStyle label({
    Color color = HudColors.tealSoft,
    double size = 11,
    double spacing = 1.6,
    FontWeight weight = FontWeight.w700,
  }) {
    return TextStyle(
      color: color,
      fontSize: size,
      letterSpacing: spacing,
      fontWeight: weight,
      fontFamily: fontFamily,
      fontFamilyFallback: fontFallback,
    );
  }
}

ThemeData buildHudTheme() {
  const scheme = ColorScheme.dark(
    primary: HudColors.teal,
    onPrimary: HudColors.background,
    secondary: HudColors.sky,
    surface: HudColors.panel,
    onSurface: HudColors.text,
    error: HudColors.red,
    outline: Color(0xFF3A5A64),
    outlineVariant: HudColors.raised,
    surfaceContainerHighest: HudColors.raised,
    secondaryContainer: Color(0xFF0D4A4A),
    onSecondaryContainer: HudColors.tealSoft,
  );
  return ThemeData(
    brightness: Brightness.dark,
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: HudColors.background,
    appBarTheme: const AppBarTheme(backgroundColor: HudColors.bar, elevation: 0, centerTitle: false),
    dialogTheme: DialogThemeData(
      backgroundColor: HudColors.panel,
      shape: BeveledRectangleBorder(
        borderRadius: BorderRadius.circular(12),
        side: const BorderSide(color: HudColors.line),
      ),
    ),
    chipTheme: ChipThemeData(
      side: const BorderSide(color: Color(0xFF294550)),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(5)),
      checkmarkColor: HudColors.tealSoft,
    ),
    tooltipTheme: TooltipThemeData(
      waitDuration: const Duration(milliseconds: 400),
      decoration: BoxDecoration(
        color: HudColors.raised,
        border: Border.all(color: HudColors.line),
        borderRadius: BorderRadius.circular(4),
      ),
      textStyle: const TextStyle(color: HudColors.text, fontSize: 11.5),
    ),
    scrollbarTheme: ScrollbarThemeData(
      thickness: WidgetStateProperty.all(4),
      thumbColor: WidgetStateProperty.all(HudColors.line),
    ),
  );
}
