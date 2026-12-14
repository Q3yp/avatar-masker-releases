import 'package:flutter/material.dart';

/// Pure-Flutter HSV color-palette picker sheet (zero external dependencies).
/// Returns `[r, g, b, 255]` when confirmed, or `null` if dismissed.
Future<List<int>?> showColorPalettePicker(
  BuildContext context,
  List<int> initialRgba,
) {
  final initColor = Color.fromARGB(
    255,
    initialRgba.isNotEmpty ? initialRgba[0] : 24,
    initialRgba.length > 1 ? initialRgba[1] : 24,
    initialRgba.length > 2 ? initialRgba[2] : 28,
  );
  return showModalBottomSheet<List<int>>(
    context: context,
    backgroundColor: const Color(0xFF1F2126),
    shape: const RoundedRectangleBorder(
      borderRadius: BorderRadius.vertical(top: Radius.circular(18)),
    ),
    builder: (_) => _ColorPaletteSheet(initial: initColor),
  );
}

class _ColorPaletteSheet extends StatefulWidget {
  const _ColorPaletteSheet({required this.initial});
  final Color initial;

  @override
  State<_ColorPaletteSheet> createState() => _ColorPaletteSheetState();
}

class _ColorPaletteSheetState extends State<_ColorPaletteSheet> {
  late HSVColor _hsv;

  static const _presets = <Color>[
    Color(0xFF16181C),
    Color(0xFF828892),
    Color(0xFFECEEF2),
    Color(0xFF07C160),
    Color(0xFF3B82F6),
    Color(0xFFF59E0B),
    Color(0xFFEF4444),
    Color(0xFFEC4899),
  ];

  @override
  void initState() {
    super.initState();
    _hsv = HSVColor.fromColor(widget.initial);
  }

  String _hex(Color c) {
    final r = (c.r * 255).round().toRadixString(16).padLeft(2, '0');
    final g = (c.g * 255).round().toRadixString(16).padLeft(2, '0');
    final b = (c.b * 255).round().toRadixString(16).padLeft(2, '0');
    return '#${(r + g + b).toUpperCase()}';
  }

  void _updateSV(Offset local, Size size) {
    final s = (local.dx / size.width).clamp(0.0, 1.0);
    final v = (1.0 - local.dy / size.height).clamp(0.0, 1.0);
    setState(() => _hsv = _hsv.withSaturation(s).withValue(v));
  }

  @override
  Widget build(BuildContext context) {
    final color = _hsv.toColor();
    return SafeArea(
      top: false,
      child: Padding(
        padding: const EdgeInsets.fromLTRB(18, 16, 18, 20),
        child: Column(
          mainAxisSize: MainAxisSize.min,
          children: [
            Row(
              children: [
                Container(
                  width: 30,
                  height: 30,
                  decoration: BoxDecoration(
                    color: color,
                    shape: BoxShape.circle,
                    border: Border.all(color: Colors.white30, width: 1.5),
                  ),
                ),
                const SizedBox(width: 10),
                Text(
                  _hex(color),
                  style: const TextStyle(
                    color: Colors.white,
                    fontFamily: 'monospace',
                    fontSize: 14,
                    fontWeight: FontWeight.w600,
                  ),
                ),
                const Spacer(),
                IconButton(
                  icon: const Icon(Icons.check_rounded, color: Color(0xFF07C160)),
                  onPressed: () {
                    Navigator.pop(context, [
                      (color.r * 255).round(),
                      (color.g * 255).round(),
                      (color.b * 255).round(),
                      255,
                    ]);
                  },
                ),
              ],
            ),
            const SizedBox(height: 12),
            // 2D Saturation / Value spectrum board
            LayoutBuilder(
              builder: (ctx, c) {
                final size = Size(c.maxWidth, 164);
                return GestureDetector(
                  onPanDown: (d) => _updateSV(d.localPosition, size),
                  onPanUpdate: (d) => _updateSV(d.localPosition, size),
                  child: ClipRRect(
                    borderRadius: BorderRadius.circular(10),
                    child: CustomPaint(
                      size: size,
                      painter: _SVBoardPainter(_hsv),
                    ),
                  ),
                );
              },
            ),
            const SizedBox(height: 14),
            // Hue rainbow bar
            LayoutBuilder(
              builder: (ctx, c) {
                void pickHue(double dx) {
                  final h = ((dx / c.maxWidth).clamp(0.0, 1.0)) * 360.0;
                  setState(() => _hsv = _hsv.withHue(h));
                }

                return GestureDetector(
                  onPanDown: (d) => pickHue(d.localPosition.dx),
                  onPanUpdate: (d) => pickHue(d.localPosition.dx),
                  child: SizedBox(
                    height: 24,
                    width: c.maxWidth,
                    child: CustomPaint(
                      painter: _HueBarPainter(_hsv.hue),
                    ),
                  ),
                );
              },
            ),
            const SizedBox(height: 14),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                for (final p in _presets)
                  GestureDetector(
                    onTap: () => setState(() => _hsv = HSVColor.fromColor(p)),
                    child: Container(
                      width: 26,
                      height: 26,
                      decoration: BoxDecoration(
                        color: p,
                        shape: BoxShape.circle,
                        border: Border.all(
                          color: _hex(p) == _hex(color)
                              ? const Color(0xFF07C160)
                              : Colors.white24,
                          width: 2,
                        ),
                      ),
                    ),
                  ),
              ],
            ),
          ],
        ),
      ),
    );
  }
}

class _SVBoardPainter extends CustomPainter {
  _SVBoardPainter(this.hsv);
  final HSVColor hsv;

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Offset.zero & size;
    final pureHue = HSVColor.fromAHSV(1, hsv.hue, 1, 1).toColor();
    canvas.drawRect(
      rect,
      Paint()
        ..shader = LinearGradient(
          colors: [Colors.white, pureHue],
        ).createShader(rect),
    );
    canvas.drawRect(
      rect,
      Paint()
        ..shader = const LinearGradient(
          begin: Alignment.topCenter,
          end: Alignment.bottomCenter,
          colors: [Colors.transparent, Colors.black],
        ).createShader(rect),
    );
    final pos = Offset(hsv.saturation * size.width, (1 - hsv.value) * size.height);
    canvas.drawCircle(
      pos,
      8,
      Paint()
        ..color = Colors.white
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2.4,
    );
    canvas.drawCircle(
      pos,
      9.5,
      Paint()
        ..color = Colors.black45
        ..style = PaintingStyle.stroke
        ..strokeWidth = 1.2,
    );
  }

  @override
  bool shouldRepaint(covariant _SVBoardPainter old) => old.hsv != hsv;
}

class _HueBarPainter extends CustomPainter {
  _HueBarPainter(this.hue);
  final double hue;

  @override
  void paint(Canvas canvas, Size size) {
    final rrect = RRect.fromRectAndRadius(
      Rect.fromLTWH(0, 4, size.width, size.height - 8),
      const Radius.circular(8),
    );
    final shader = const LinearGradient(
      colors: [
        Color(0xFFFF0000),
        Color(0xFFFFFF00),
        Color(0xFF00FF00),
        Color(0xFF00FFFF),
        Color(0xFF0000FF),
        Color(0xFFFF00FF),
        Color(0xFFFF0000),
      ],
    ).createShader(rrect.outerRect);
    canvas.drawRRect(rrect, Paint()..shader = shader);

    final x = (hue / 360.0).clamp(0.0, 1.0) * size.width;
    final c = Offset(x, size.height / 2);
    canvas.drawCircle(c, 9, Paint()..color = HSVColor.fromAHSV(1, hue, 1, 1).toColor());
    canvas.drawCircle(
      c,
      9,
      Paint()
        ..color = Colors.white
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2.2,
    );
  }

  @override
  bool shouldRepaint(covariant _HueBarPainter old) => old.hue != hue;
}
