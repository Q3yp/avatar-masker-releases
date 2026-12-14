import 'dart:convert';

enum MaskClass {
  avatar('Avatar'),
  username('Username'),
  manual('Manual');

  const MaskClass(this.wire);
  final String wire;

  static MaskClass fromWire(String s) {
    return MaskClass.values.firstWhere(
      (e) => e.wire == s,
      orElse: () => MaskClass.manual,
    );
  }
}

enum RedactMode {
  mosaic('Mosaic'),
  colorBlock('ColorBlock'),
  frosted('Frosted'),
  blur('Blur'),
  solid('Solid');

  const RedactMode(this.wire);
  final String wire;

  static RedactMode fromWire(String s) {
    return RedactMode.values.firstWhere(
      (e) => e.wire == s,
      orElse: () => RedactMode.mosaic,
    );
  }
}

class MaskBox {
  MaskBox({
    required this.id,
    required this.cls,
    required this.rect,
    required this.score,
    required this.enabled,
  });

  final int id;
  final MaskClass cls;

  /// `[x1, y1, x2, y2]` in original image pixels.
  final List<double> rect;
  final double score;
  bool enabled;

  MaskBox copyWith({bool? enabled}) => MaskBox(
        id: id,
        cls: cls,
        rect: List<double>.from(rect),
        score: score,
        enabled: enabled ?? this.enabled,
      );

  Map<String, dynamic> toJson() => {
        'id': id,
        'cls': cls.wire,
        'rect': rect,
        'score': score,
        'enabled': enabled,
      };

  factory MaskBox.fromJson(Map<String, dynamic> j) => MaskBox(
        id: (j['id'] as num).toInt(),
        cls: MaskClass.fromWire(j['cls'] as String),
        rect: (j['rect'] as List).map((e) => (e as num).toDouble()).toList(),
        score: (j['score'] as num).toDouble(),
        enabled: j['enabled'] as bool? ?? true,
      );
}

class MaskStyle {
  MaskStyle({
    this.mode = RedactMode.mosaic,
    this.mosaicSize = 24,
    this.mosaicGray = 0.78,
    this.colorBlockGrid = 2,
    this.blurSigma = 10.0,
    this.solidColor = const [24, 24, 28, 255],
    this.padRatio = 0.06,
    this.maskAvatar = true,
    this.maskUsername = true,
  });

  RedactMode mode;
  int mosaicSize;
  double mosaicGray;
  int colorBlockGrid;
  double blurSigma;
  List<int> solidColor;
  double padRatio;
  bool maskAvatar;
  bool maskUsername;

  MaskStyle copyWith({
    RedactMode? mode,
    int? mosaicSize,
    double? mosaicGray,
    int? colorBlockGrid,
    double? blurSigma,
    List<int>? solidColor,
    double? padRatio,
    bool? maskAvatar,
    bool? maskUsername,
  }) =>
      MaskStyle(
        mode: mode ?? this.mode,
        mosaicSize: mosaicSize ?? this.mosaicSize,
        mosaicGray: mosaicGray ?? this.mosaicGray,
        colorBlockGrid: colorBlockGrid ?? this.colorBlockGrid,
        blurSigma: blurSigma ?? this.blurSigma,
        solidColor: solidColor ?? List<int>.from(this.solidColor),
        padRatio: padRatio ?? this.padRatio,
        maskAvatar: maskAvatar ?? this.maskAvatar,
        maskUsername: maskUsername ?? this.maskUsername,
      );

  Map<String, dynamic> toJson() => {
        'mode': mode.wire,
        'mosaic_size': mosaicSize,
        'mosaic_gray': mosaicGray,
        'color_block_grid': colorBlockGrid,
        'blur_sigma': blurSigma,
        'solid_color': solidColor,
        'pad_ratio': padRatio,
        'mask_avatar': maskAvatar,
        'mask_username': maskUsername,
      };

  factory MaskStyle.fromJson(Map<String, dynamic> j) => MaskStyle(
        mode: RedactMode.fromWire(j['mode'] as String? ?? 'Mosaic'),
        mosaicSize: (j['mosaic_size'] as num?)?.toInt() ?? 24,
        mosaicGray: (j['mosaic_gray'] as num?)?.toDouble() ?? 0.78,
        colorBlockGrid: (j['color_block_grid'] as num?)?.toInt() ?? 2,
        blurSigma: (j['blur_sigma'] as num?)?.toDouble() ?? 10.0,
        solidColor: (j['solid_color'] as List?)
                ?.map((e) => (e as num).toInt())
                .toList() ??
            const [24, 24, 28, 255],
        padRatio: (j['pad_ratio'] as num?)?.toDouble() ?? 0.06,
        maskAvatar: j['mask_avatar'] as bool? ?? true,
        maskUsername: j['mask_username'] as bool? ?? true,
      );

  String encode() => jsonEncode(toJson());
}

class DetectResult {
  DetectResult({
    required this.width,
    required this.height,
    required this.elapsedMs,
    required this.boxes,
  });

  final int width;
  final int height;
  final double elapsedMs;
  final List<MaskBox> boxes;
}

class HistoryItem {
  HistoryItem({
    required this.id,
    required this.createdTs,
    required this.width,
    required this.height,
    required this.origPath,
    required this.maskedPath,
    required this.boxes,
    required this.style,
    required this.confThreshold,
  });

  final String id;
  final int createdTs;
  final int width;
  final int height;
  final String origPath;
  final String maskedPath;
  List<MaskBox> boxes;
  MaskStyle style;
  double confThreshold;

  Map<String, dynamic> toJson() => {
        'id': id,
        'created_ts': createdTs,
        'width': width,
        'height': height,
        'boxes': boxes.map((b) => b.toJson()).toList(),
        'style': style.toJson(),
        'conf_threshold': confThreshold,
      };

  factory HistoryItem.fromJson(
    Map<String, dynamic> j, {
    required String origPath,
    required String maskedPath,
  }) =>
      HistoryItem(
        id: j['id'] as String,
        createdTs: (j['created_ts'] as num).toInt(),
        width: (j['width'] as num).toInt(),
        height: (j['height'] as num).toInt(),
        origPath: origPath,
        maskedPath: maskedPath,
        boxes: (j['boxes'] as List)
            .map((e) => MaskBox.fromJson(e as Map<String, dynamic>))
            .toList(),
        style: MaskStyle.fromJson(j['style'] as Map<String, dynamic>),
        confThreshold: (j['conf_threshold'] as num?)?.toDouble() ?? 0.30,
      );
}
