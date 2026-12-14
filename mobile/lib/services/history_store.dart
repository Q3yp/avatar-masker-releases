import 'dart:convert';
import 'dart:io';

import 'package:path_provider/path_provider.dart';
import 'package:shared_preferences/shared_preferences.dart';

import '../models/mask_models.dart';

/// Non-destructive local history store (`history/<id>/{orig.png, masked.png, meta.json}`).
class HistoryStore {
  HistoryStore._();
  static final HistoryStore instance = HistoryStore._();

  static const _prefStyleKey = 'default_mask_style_v1';
  static const _prefConfKey = 'default_conf_threshold_v1';

  Future<Directory> _rootDir() async {
    final base = await getApplicationDocumentsDirectory();
    final dir = Directory('${base.path}/history');
    if (!await dir.exists()) {
      await dir.create(recursive: true);
    }
    return dir;
  }

  Future<MaskStyle> loadDefaultStyle() async {
    final prefs = await SharedPreferences.getInstance();
    final raw = prefs.getString(_prefStyleKey);
    if (raw != null) {
      try {
        return MaskStyle.fromJson(jsonDecode(raw) as Map<String, dynamic>);
      } catch (_) {}
    }
    return MaskStyle();
  }

  Future<void> saveDefaultStyle(MaskStyle style) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setString(_prefStyleKey, style.encode());
  }

  Future<double> loadDefaultConf() async {
    final prefs = await SharedPreferences.getInstance();
    return prefs.getDouble(_prefConfKey) ?? 0.30;
  }

  Future<void> saveDefaultConf(double conf) async {
    final prefs = await SharedPreferences.getInstance();
    await prefs.setDouble(_prefConfKey, conf);
  }

  Future<List<HistoryItem>> list() async {
    final root = await _rootDir();
    final items = <HistoryItem>[];
    await for (final ent in root.list()) {
      if (ent is! Directory) continue;
      final metaFile = File('${ent.path}/meta.json');
      final origFile = File('${ent.path}/orig.png');
      final maskedFile = File('${ent.path}/masked.png');
      if (!await metaFile.exists() ||
          !await origFile.exists() ||
          !await maskedFile.exists()) {
        continue;
      }
      try {
        final j = jsonDecode(await metaFile.readAsString()) as Map<String, dynamic>;
        items.add(HistoryItem.fromJson(
          j,
          origPath: origFile.path,
          maskedPath: maskedFile.path,
        ));
      } catch (_) {}
    }
    items.sort((a, b) => b.createdTs.compareTo(a.createdTs));
    return items;
  }

  Future<HistoryItem> createEntry({
    required String sourcePath,
    required DetectResult det,
    required MaskStyle style,
    required double confThreshold,
  }) async {
    final root = await _rootDir();
    final nowMs = DateTime.now().millisecondsSinceEpoch;
    final id = '$nowMs';
    final itemDir = Directory('${root.path}/$id');
    await itemDir.create(recursive: true);

    final origPath = '${itemDir.path}/orig.png';
    final maskedPath = '${itemDir.path}/masked.png';
    await File(sourcePath).copy(origPath);

    final item = HistoryItem(
      id: id,
      createdTs: nowMs ~/ 1000,
      width: det.width,
      height: det.height,
      origPath: origPath,
      maskedPath: maskedPath,
      boxes: det.boxes,
      style: style.copyWith(),
      confThreshold: confThreshold,
    );
    await saveMeta(item);
    return item;
  }

  Future<void> saveMeta(HistoryItem item) async {
    final root = await _rootDir();
    final metaFile = File('${root.path}/${item.id}/meta.json');
    await metaFile.writeAsString(jsonEncode(item.toJson()));
  }

  Future<void> delete(String id) async {
    final root = await _rootDir();
    final dir = Directory('${root.path}/$id');
    if (await dir.exists()) {
      await dir.delete(recursive: true);
    }
  }
}
