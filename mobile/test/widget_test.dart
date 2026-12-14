import 'package:avatar_masker_mobile/models/mask_models.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('MaskStyle defaults and JSON roundtrip match masker-core schema', () {
    final style = MaskStyle();
    expect(style.mode, RedactMode.mosaic);
    expect(style.mosaicSize, 24);
    expect(style.mosaicGray, closeTo(0.78, 1e-6));

    final parsed = MaskStyle.fromJson(style.toJson());
    expect(parsed.mode, RedactMode.mosaic);
    expect(parsed.mosaicSize, 24);
    expect(parsed.mosaicGray, closeTo(0.78, 1e-6));
  });

  test('MaskBox JSON roundtrip matches masker-core schema', () {
    final box = MaskBox(
      id: 1,
      cls: MaskClass.avatar,
      rect: [10.0, 20.0, 50.0, 60.0],
      score: 0.92,
      enabled: true,
    );
    final parsed = MaskBox.fromJson(box.toJson());
    expect(parsed.cls, MaskClass.avatar);
    expect(parsed.rect, [10.0, 20.0, 50.0, 60.0]);
    expect(parsed.enabled, isTrue);
  });
}
