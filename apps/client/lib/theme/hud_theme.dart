import 'package:flutter/material.dart';

/// Colours of the app. Every screen takes its colours from here, so the look can be changed in one place.
abstract final class HudColors {
  // Surfaces, from the back of the window to the front.
  static const background = Color(0xFF070C10);
  static const bar = Color(0xFF0A1116);
  static const field = Color(0xFF0A1217);
  static const panel = Color(0xFF0E171D);
  static const raised = Color(0xFF17242C);

  // Accents. Teal means "active" or "press this"; the others only carry a meaning: fine, look here, failed.
  static const teal = Color(0xFF2DD4BF);
  static const tealSoft = Color(0xFF86EADD);
  static const tealDeep = Color(0xFF0F766E);
  static const sky = Color(0xFF62B8F5);
  static const green = Color(0xFF52CC7E);
  static const red = Color(0xFFF4737C);
  static const redDeep = Color(0xFF8C2F39);
  static const amber = Color(0xFFF2B84B);
  static const steel = Color(0xFFA9BAC4);

  // Text. Both are easy to read on every surface above.
  static const text = Color(0xFFE8F0F2);
  static const textDim = Color(0xFF96A9B3);

  static const line = Color(0xFF2B3D47);
  static const lineSoft = Color(0xFF1B2932);
}

/// The only text sizes in use, so that pages look related.
abstract final class HudText {
  /// For code and file contents.
  static const fontFamily = 'Cascadia Mono';
  static const fontFallback = ['Consolas', 'Courier New', 'monospace'];

  static const page = TextStyle(color: HudColors.text, fontSize: 20, fontWeight: FontWeight.w600, height: 1.25);
  static const section = TextStyle(color: HudColors.text, fontSize: 14, fontWeight: FontWeight.w600, height: 1.35);
  static const strong = TextStyle(color: HudColors.text, fontSize: 13, fontWeight: FontWeight.w600, height: 1.4);
  static const body = TextStyle(color: HudColors.text, fontSize: 13, height: 1.45);
  static const dim = TextStyle(color: HudColors.textDim, fontSize: 12, height: 1.4);

  /// Numbers that change in place: every digit has the same width, so nothing jumps.
  static TextStyle number({Color color = HudColors.text, double size = 12, FontWeight weight = FontWeight.w600}) =>
      TextStyle(color: color, fontSize: size, fontWeight: weight, fontFeatures: const [FontFeature.tabularFigures()]);
}

/// Corner sizes: small for things inside a card, medium for buttons and fields, large for cards and panels.
abstract final class HudRadius {
  static const small = BorderRadius.all(Radius.circular(6));
  static const medium = BorderRadius.all(Radius.circular(8));
  static const large = BorderRadius.all(Radius.circular(12));
  static const pill = BorderRadius.all(Radius.circular(999));
}

ThemeData buildHudTheme() {
  const scheme = ColorScheme.dark(
    primary: HudColors.teal,
    onPrimary: Color(0xFF042B27),
    secondary: HudColors.sky,
    surface: HudColors.panel,
    onSurface: HudColors.text,
    onSurfaceVariant: HudColors.textDim,
    error: HudColors.red,
    outline: HudColors.line,
    outlineVariant: HudColors.lineSoft,
    surfaceContainerHighest: HudColors.raised,
    secondaryContainer: Color(0xFF12403D),
    onSecondaryContainer: HudColors.tealSoft,
  );
  const button = RoundedRectangleBorder(borderRadius: HudRadius.medium);
  // Component themes replace the normal text style, so they have to name the font of the platform themselves.
  final font = ThemeData(brightness: Brightness.dark).textTheme.bodyMedium!.fontFamily;
  TextStyle own(TextStyle style) => style.copyWith(fontFamily: font);
  final buttonText = own(const TextStyle(fontSize: 13, fontWeight: FontWeight.w600));
  const buttonPadding = EdgeInsets.symmetric(horizontal: 14, vertical: 10);
  OutlineInputBorder fieldBorder(Color color, [double width = 1]) =>
      OutlineInputBorder(borderRadius: HudRadius.medium, borderSide: BorderSide(color: color, width: width));

  return ThemeData(
    brightness: Brightness.dark,
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: HudColors.background,
    dividerTheme: const DividerThemeData(color: HudColors.lineSoft, space: 1, thickness: 1),
    appBarTheme: AppBarTheme(
      backgroundColor: HudColors.bar,
      surfaceTintColor: Colors.transparent,
      elevation: 0,
      centerTitle: false,
      titleTextStyle: own(const TextStyle(color: HudColors.text, fontSize: 16, fontWeight: FontWeight.w600)),
    ),
    navigationBarTheme: NavigationBarThemeData(
      backgroundColor: HudColors.bar,
      surfaceTintColor: Colors.transparent,
      height: 66,
      labelTextStyle: WidgetStateProperty.resolveWith(
        (states) => TextStyle(
          fontFamily: font,
          color: states.contains(WidgetState.selected) ? HudColors.text : HudColors.textDim,
          fontSize: 12,
          fontWeight: states.contains(WidgetState.selected) ? FontWeight.w600 : FontWeight.w400,
        ),
      ),
      iconTheme: WidgetStateProperty.resolveWith(
        (states) => IconThemeData(
          size: 22,
          color: states.contains(WidgetState.selected) ? HudColors.tealSoft : HudColors.textDim,
        ),
      ),
    ),
    filledButtonTheme: FilledButtonThemeData(
      style: FilledButton.styleFrom(shape: button, textStyle: buttonText, padding: buttonPadding, minimumSize: const Size(0, 40)),
    ),
    elevatedButtonTheme: ElevatedButtonThemeData(
      style: ElevatedButton.styleFrom(
        backgroundColor: HudColors.raised,
        foregroundColor: HudColors.text,
        elevation: 0,
        shape: button,
        textStyle: buttonText,
        padding: buttonPadding,
        minimumSize: const Size(0, 40),
      ),
    ),
    outlinedButtonTheme: OutlinedButtonThemeData(
      style: OutlinedButton.styleFrom(
        foregroundColor: HudColors.text,
        side: const BorderSide(color: HudColors.line),
        shape: button,
        textStyle: buttonText,
        padding: buttonPadding,
        minimumSize: const Size(0, 40),
      ),
    ),
    textButtonTheme: TextButtonThemeData(
      style: TextButton.styleFrom(shape: button, textStyle: buttonText, padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 8)),
    ),
    iconButtonTheme: IconButtonThemeData(style: IconButton.styleFrom(foregroundColor: HudColors.textDim, shape: button)),
    inputDecorationTheme: InputDecorationTheme(
      filled: true,
      fillColor: HudColors.field,
      isDense: true,
      contentPadding: const EdgeInsets.symmetric(horizontal: 12, vertical: 13),
      hintStyle: const TextStyle(color: HudColors.textDim, fontSize: 13),
      labelStyle: const TextStyle(color: HudColors.textDim, fontSize: 13),
      prefixIconColor: HudColors.textDim,
      suffixIconColor: HudColors.textDim,
      border: fieldBorder(HudColors.line),
      enabledBorder: fieldBorder(HudColors.line),
      focusedBorder: fieldBorder(HudColors.teal, 1.5),
    ),
    switchTheme: SwitchThemeData(
      thumbColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? const Color(0xFF042B27) : HudColors.textDim,
      ),
      trackColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? HudColors.teal : HudColors.raised,
      ),
      trackOutlineColor: WidgetStateProperty.resolveWith(
        (states) => states.contains(WidgetState.selected) ? HudColors.teal : HudColors.line,
      ),
    ),
    listTileTheme: ListTileThemeData(
      titleTextStyle: own(HudText.strong),
      subtitleTextStyle: own(HudText.dim),
      iconColor: HudColors.textDim,
    ),
    popupMenuTheme: PopupMenuThemeData(
      color: HudColors.raised,
      surfaceTintColor: Colors.transparent,
      textStyle: own(HudText.body),
      shape: const RoundedRectangleBorder(borderRadius: HudRadius.medium, side: BorderSide(color: HudColors.line)),
    ),
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: HudColors.raised,
      contentTextStyle: own(HudText.body),
      shape: const RoundedRectangleBorder(borderRadius: HudRadius.medium, side: BorderSide(color: HudColors.line)),
    ),
    dialogTheme: DialogThemeData(
      backgroundColor: HudColors.panel,
      surfaceTintColor: Colors.transparent,
      titleTextStyle: own(const TextStyle(color: HudColors.text, fontSize: 18, fontWeight: FontWeight.w600)),
      contentTextStyle: own(HudText.body),
      shape: const RoundedRectangleBorder(borderRadius: HudRadius.large, side: BorderSide(color: HudColors.line)),
    ),
    chipTheme: ChipThemeData(
      backgroundColor: Colors.transparent,
      selectedColor: const Color(0xFF12403D),
      labelStyle: own(const TextStyle(color: HudColors.text, fontSize: 12)),
      side: const BorderSide(color: HudColors.line),
      shape: const RoundedRectangleBorder(borderRadius: HudRadius.medium),
      showCheckmark: false,
      checkmarkColor: HudColors.tealSoft,
      deleteIconColor: HudColors.textDim,
      padding: const EdgeInsets.all(6),
    ),
    tooltipTheme: TooltipThemeData(
      waitDuration: const Duration(milliseconds: 400),
      decoration: const BoxDecoration(
        color: HudColors.raised,
        border: Border.fromBorderSide(BorderSide(color: HudColors.line)),
        borderRadius: HudRadius.small,
      ),
      textStyle: own(const TextStyle(color: HudColors.text, fontSize: 12)),
    ),
    badgeTheme: const BadgeThemeData(backgroundColor: HudColors.amber, textColor: HudColors.background),
    progressIndicatorTheme: const ProgressIndicatorThemeData(color: HudColors.teal, linearTrackColor: HudColors.raised),
    scrollbarTheme: ScrollbarThemeData(
      thickness: WidgetStateProperty.all(6),
      radius: const Radius.circular(3),
      thumbColor: WidgetStateProperty.all(HudColors.line),
    ),
  );
}
