import 'dart:async';
import 'dart:io';

import 'package:flutter/material.dart';
import 'package:gal/gal.dart';
import 'package:image_picker/image_picker.dart';
import 'package:permission_handler/permission_handler.dart';
import 'package:receive_sharing_intent/receive_sharing_intent.dart';
import 'package:share_plus/share_plus.dart';

import '../ffi/masker_ffi.dart';
import '../models/mask_models.dart';
import '../services/history_store.dart';
import '../widgets/color_picker_sheet.dart';
import 'editor_screen.dart';

const _canvasBg = Color(0xFFF4F5F7);
const _surface = Color(0xFFFFFFFF);
const _border = Color(0xFFE0E3E9);
const _ink = Color(0xFF181B22);
const _inkMuted = Color(0xFF737A86);
const _barBg = Color(0xFF232529);
const _wechatGreen = Color(0xFF07C160);
const _danger = Color(0xFFEF4444);

class GalleryScreen extends StatefulWidget {
  const GalleryScreen({super.key});

  @override
  State<GalleryScreen> createState() => _GalleryScreenState();
}

class _GalleryScreenState extends State<GalleryScreen> {
  final _picker = ImagePicker();
  StreamSubscription<List<SharedMediaFile>>? _shareSub;
  Future<void>? _initFuture;

  List<HistoryItem> _items = [];
  bool _engineReady = false;
  bool _busy = false;
  String? _engineErr;

  @override
  void initState() {
    super.initState();
    _initFuture = _bootstrap();
  }

  Future<void> _bootstrap() async {
    final loaded = await HistoryStore.instance.list();
    if (mounted) setState(() => _items = loaded);

    await MaskerFfiService.instance.init();
    if (mounted) {
      setState(() {
        _engineReady = MaskerFfiService.instance.isReady;
        _engineErr = MaskerFfiService.instance.initError;
      });
    }

    // Receive screenshots shared directly from iOS/Android system Share Sheet
    try {
      _shareSub = ReceiveSharingIntent.instance.getMediaStream().listen((files) {
        _handleSharedFiles(files);
      });
      final initial = await ReceiveSharingIntent.instance.getInitialMedia();
      if (initial.isNotEmpty) {
        await _handleSharedFiles(initial);
        ReceiveSharingIntent.instance.reset();
      }
    } catch (_) {}
  }

  @override
  void dispose() {
    _shareSub?.cancel();
    super.dispose();
  }

  void _showSnack(String msg, {bool openSettings = false}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).hideCurrentSnackBar();
    ScaffoldMessenger.of(context).showSnackBar(
      SnackBar(
        content: Text(msg, style: const TextStyle(fontSize: 13)),
        backgroundColor: _barBg,
        behavior: SnackBarBehavior.floating,
        duration: const Duration(seconds: 3),
        action: openSettings
            ? SnackBarAction(
                label: '去设置',
                textColor: _wechatGreen,
                onPressed: openAppSettings,
              )
            : null,
      ),
    );
  }

  /// Request Android 13+/14+ granular photo permissions (`READ_MEDIA_IMAGES` /
  /// `READ_MEDIA_VISUAL_USER_SELECTED`) or Android <=12 storage permission.
  /// Returns true if full or limited access is available (or if system photo picker can proceed).
  Future<bool> _ensurePhotoPermission() async {
    if (!Platform.isAndroid && !Platform.isIOS) return true;
    try {
      var status = await Permission.photos.status;
      if (status.isGranted || status.isLimited) return true;

      status = await Permission.photos.request();
      if (status.isGranted || status.isLimited) return true;

      // Legacy Android <= 12 fallback
      if (Platform.isAndroid) {
        var storage = await Permission.storage.status;
        if (storage.isGranted) return true;
        storage = await Permission.storage.request();
        if (storage.isGranted) return true;
      }

      if (status.isPermanentlyDenied) {
        _showSnack('请在系统设置中允许访问照片/图片', openSettings: true);
        return false;
      }
      // On Android 13+, system Photo Picker still works even if READ_MEDIA_IMAGES is declined
      return true;
    } catch (_) {
      return true;
    }
  }

  Future<bool> _ensureEngineReady() async {
    if (_engineReady) return true;
    await _initFuture;
    if (_engineReady) return true;
    _showSnack('模型初始化失败: ${_engineErr ?? "未知错误"}');
    return false;
  }

  Future<void> _handleSharedFiles(List<SharedMediaFile> files) async {
    final paths = files
        .where((f) => f.type == SharedMediaType.image && f.path.isNotEmpty)
        .map((f) => f.path)
        .toList();
    if (paths.isEmpty) return;
    if (!await _ensureEngineReady()) return;
    if (paths.length == 1) {
      await _processAndOpen(paths.first);
    } else {
      await _processBatch(paths);
    }
  }

  Future<void> _pickSingle() async {
    try {
      final ok = await _ensurePhotoPermission();
      if (!ok) return;
      final x = await _picker.pickImage(
        source: ImageSource.gallery,
        requestFullMetadata: false,
      );
      if (x != null) {
        await _processAndOpen(x.path);
      }
    } catch (e) {
      _showSnack('选图失败: $e', openSettings: true);
    }
  }

  Future<void> _pickBatch() async {
    try {
      final ok = await _ensurePhotoPermission();
      if (!ok) return;
      final xs = await _picker.pickMultiImage(requestFullMetadata: false);
      if (xs.isEmpty) return;
      if (xs.length == 1) {
        await _processAndOpen(xs.first.path);
      } else {
        await _processBatch(xs.map((e) => e.path).toList());
      }
    } catch (e) {
      _showSnack('批量选图失败: $e', openSettings: true);
    }
  }

  Future<HistoryItem?> _processOne(String path) async {
    if (!await _ensureEngineReady()) return null;
    final style = await HistoryStore.instance.loadDefaultStyle();
    final conf = await HistoryStore.instance.loadDefaultConf();
    final det = await MaskerFfiService.instance.detectFile(path, slice2d: true);
    final item = await HistoryStore.instance.createEntry(
      sourcePath: path,
      det: det,
      style: style,
      confThreshold: conf,
    );
    await MaskerFfiService.instance.renderFile(
      origPath: item.origPath,
      outPath: item.maskedPath,
      boxes: item.boxes,
      style: item.style,
      confThreshold: item.confThreshold,
    );
    return item;
  }

  Future<void> _processAndOpen(String path) async {
    if (_busy) return;
    if (!await _ensureEngineReady()) return;
    setState(() => _busy = true);
    try {
      final item = await _processOne(path);
      if (item != null && mounted) {
        setState(() => _items.insert(0, item));
        await _openEditor(item);
      }
    } catch (e) {
      _showSnack('处理失败: $e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _processBatch(List<String> paths) async {
    if (_busy) return;
    if (!await _ensureEngineReady()) return;
    setState(() => _busy = true);
    var okCount = 0;
    try {
      for (final p in paths) {
        final item = await _processOne(p);
        if (item != null && mounted) {
          okCount++;
          setState(() => _items.insert(0, item));
        }
      }
      _showSnack('✓ 已处理 $okCount 张');
    } catch (e) {
      _showSnack('批量处理异常: $e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  Future<void> _saveItemToPhotos(HistoryItem item) async {
    try {
      final has = await Gal.hasAccess(toAlbum: false);
      if (!has) {
        final granted = await Gal.requestAccess(toAlbum: false);
        if (!granted) {
          _showSnack('请允许写入相册权限', openSettings: true);
          return;
        }
      }
      await Gal.putImage(item.maskedPath);
      _showSnack('✓ 已存相册');
    } catch (e) {
      _showSnack('保存失败: $e');
    }
  }

  Future<void> _openEditor(HistoryItem item) async {
    await Navigator.of(context).push(
      MaterialPageRoute(builder: (_) => EditorScreen(item: item)),
    );
    final refreshed = await HistoryStore.instance.list();
    if (mounted) setState(() => _items = refreshed);
  }

  Future<void> _deleteItem(HistoryItem item) async {
    await HistoryStore.instance.delete(item.id);
    if (mounted) {
      setState(() => _items.removeWhere((e) => e.id == item.id));
    }
  }

  Future<void> _openDefaultStyleSheet() async {
    var style = await HistoryStore.instance.loadDefaultStyle();
    if (!mounted) return;
    await showModalBottomSheet<void>(
      context: context,
      backgroundColor: _barBg,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(16)),
      ),
      builder: (ctx) => StatefulBuilder(
        builder: (ctx, setModal) => Padding(
          padding: const EdgeInsets.fromLTRB(18, 16, 18, 28),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Row(
                mainAxisAlignment: MainAxisAlignment.center,
                children: [
                  for (final entry in const [
                    (RedactMode.mosaic, Icons.grid_on_rounded),
                    (RedactMode.colorBlock, Icons.grid_view_rounded),
                    (RedactMode.frosted, Icons.grain_rounded),
                    (RedactMode.blur, Icons.blur_on_rounded),
                    (RedactMode.solid, Icons.square_rounded),
                  ])
                    IconButton(
                      icon: Icon(
                        entry.$2,
                        color: style.mode == entry.$1
                            ? _wechatGreen
                            : Colors.white70,
                      ),
                      onPressed: () {
                        setModal(() => style.mode = entry.$1);
                        HistoryStore.instance.saveDefaultStyle(style);
                      },
                    ),
                ],
              ),
              if (style.mode == RedactMode.mosaic) ...[
                _sheetSlider(
                  label: '粒度',
                  valText: '${style.mosaicSize}',
                  value: style.mosaicSize.toDouble().clamp(12, 56),
                  min: 12,
                  max: 56,
                  onChanged: (v) {
                    setModal(() => style.mosaicSize = v.round());
                    HistoryStore.instance.saveDefaultStyle(style);
                  },
                ),
                _sheetSlider(
                  label: '灰度',
                  valText: '${(style.mosaicGray * 100).round()}%',
                  value: style.mosaicGray.clamp(0, 1),
                  min: 0,
                  max: 1,
                  onChanged: (v) {
                    setModal(() => style.mosaicGray = v);
                    HistoryStore.instance.saveDefaultStyle(style);
                  },
                ),
              ],
              if (style.mode == RedactMode.colorBlock) ...[
                _sheetSlider(
                  label: '格数',
                  valText: '${style.colorBlockGrid}×${style.colorBlockGrid}',
                  value: style.colorBlockGrid.toDouble().clamp(2, 4),
                  min: 2,
                  max: 4,
                  onChanged: (v) {
                    setModal(() => style.colorBlockGrid = v.round());
                    HistoryStore.instance.saveDefaultStyle(style);
                  },
                ),
              ],
              if (style.mode == RedactMode.frosted || style.mode == RedactMode.blur) ...[
                _sheetSlider(
                  label: '强度',
                  valText: style.blurSigma.toStringAsFixed(0),
                  value: style.blurSigma.clamp(4, 24),
                  min: 4,
                  max: 24,
                  onChanged: (v) {
                    setModal(() => style.blurSigma = v);
                    HistoryStore.instance.saveDefaultStyle(style);
                  },
                ),
              ],
              if (style.mode == RedactMode.solid) ...[
                const SizedBox(height: 8),
                Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    for (final col in const [
                      [22, 24, 28, 255],
                      [130, 136, 146, 255],
                      [236, 238, 242, 255],
                      [7, 193, 96, 255],
                    ])
                      GestureDetector(
                        onTap: () {
                          setModal(() => style.solidColor = List<int>.from(col));
                          HistoryStore.instance.saveDefaultStyle(style);
                        },
                        child: Container(
                          width: 26,
                          height: 26,
                          margin: const EdgeInsets.symmetric(horizontal: 6),
                          decoration: BoxDecoration(
                            shape: BoxShape.circle,
                            color: Color.fromARGB(255, col[0], col[1], col[2]),
                            border: Border.all(
                              color: style.solidColor[0] == col[0] &&
                                      style.solidColor[1] == col[1] &&
                                      style.solidColor[2] == col[2]
                                  ? _wechatGreen
                                  : Colors.white24,
                              width: 2,
                            ),
                          ),
                        ),
                      ),
                    GestureDetector(
                      onTap: () async {
                        final picked = await showColorPalettePicker(
                          ctx,
                          style.solidColor,
                        );
                        if (picked != null) {
                          setModal(() => style.solidColor = picked);
                          HistoryStore.instance.saveDefaultStyle(style);
                        }
                      },
                      child: Container(
                        width: 28,
                        height: 28,
                        margin: const EdgeInsets.symmetric(horizontal: 6),
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          gradient: const SweepGradient(
                            colors: [
                              Color(0xFFFF4D4F),
                              Color(0xFFFAAD14),
                              Color(0xFF52C41A),
                              Color(0xFF1677FF),
                              Color(0xFFEB2F96),
                              Color(0xFFFF4D4F),
                            ],
                          ),
                          border: Border.all(color: Colors.white54, width: 1.5),
                        ),
                        child: const Icon(Icons.palette_outlined, size: 15, color: Colors.white),
                      ),
                    ),
                  ],
                ),
              ],
            ],
          ),
        ),
      ),
    );
  }

  Widget _sheetSlider({
    required String label,
    required String valText,
    required double value,
    required double min,
    required double max,
    required ValueChanged<double> onChanged,
  }) {
    return Row(
      children: [
        SizedBox(
          width: 32,
          child: Text(label, style: const TextStyle(color: Colors.white70, fontSize: 12)),
        ),
        Expanded(
          child: Slider(
            value: value,
            min: min,
            max: max,
            activeColor: _wechatGreen,
            inactiveColor: Colors.white24,
            onChanged: onChanged,
          ),
        ),
        SizedBox(
          width: 38,
          child: Text(
            valText,
            textAlign: TextAlign.right,
            style: const TextStyle(color: Colors.white54, fontSize: 12),
          ),
        ),
      ],
    );
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: _canvasBg,
      body: SafeArea(
        child: Column(
          children: [
            // Slim pure-icon top bar
            Padding(
              padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 8),
              child: Row(
                children: [
                  _topActionBtn(
                    icon: Icons.add_photo_alternate_outlined,
                    primary: true,
                    tooltip: '选图打码',
                    onTap: _pickSingle,
                  ),
                  const SizedBox(width: 8),
                  _topActionBtn(
                    icon: Icons.layers_outlined,
                    tooltip: '批量打码',
                    onTap: _pickBatch,
                  ),
                  const Spacer(),
                  if (_busy)
                    const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        color: _wechatGreen,
                      ),
                    )
                  else
                    GestureDetector(
                      onTap: _engineErr != null
                          ? () => _showSnack('引擎错误: $_engineErr')
                          : null,
                      child: Container(
                        width: 9,
                        height: 9,
                        decoration: BoxDecoration(
                          shape: BoxShape.circle,
                          color: _engineErr != null
                              ? _danger
                              : (_engineReady ? _wechatGreen : _inkMuted),
                        ),
                      ),
                    ),
                  const SizedBox(width: 10),
                  _topActionBtn(
                    icon: Icons.settings_outlined,
                    tooltip: '默认样式',
                    onTap: _openDefaultStyleSheet,
                  ),
                ],
              ),
            ),

            // Visible error strip only if native FFI engine failed to load
            if (_engineErr != null)
              Container(
                margin: const EdgeInsets.fromLTRB(12, 0, 12, 8),
                padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
                decoration: BoxDecoration(
                  color: _danger.withValues(alpha: 0.12),
                  borderRadius: BorderRadius.circular(10),
                ),
                child: Text(
                  _engineErr!,
                  style: const TextStyle(color: _danger, fontSize: 12),
                  maxLines: 3,
                  overflow: TextOverflow.ellipsis,
                ),
              ),

            // Pure thumbnail gallery or minimal centered empty pick target
            Expanded(
              child: _items.isEmpty
                  ? Center(
                      child: GestureDetector(
                        onTap: _pickSingle,
                        child: Container(
                          width: 156,
                          height: 132,
                          decoration: BoxDecoration(
                            color: _surface,
                            borderRadius: BorderRadius.circular(18),
                            border: Border.all(color: _border),
                          ),
                          child: Center(
                            child: Container(
                              width: 52,
                              height: 52,
                              decoration: const BoxDecoration(
                                color: Color(0xFFEBEDF1),
                                shape: BoxShape.circle,
                              ),
                              child: const Icon(
                                Icons.add_photo_alternate_outlined,
                                color: _ink,
                                size: 24,
                              ),
                            ),
                          ),
                        ),
                      ),
                    )
                  : GridView.builder(
                      padding: const EdgeInsets.fromLTRB(12, 4, 12, 16),
                      gridDelegate:
                          const SliverGridDelegateWithFixedCrossAxisCount(
                        crossAxisCount: 2,
                        crossAxisSpacing: 10,
                        mainAxisSpacing: 10,
                        childAspectRatio: 0.92,
                      ),
                      itemCount: _items.length,
                      itemBuilder: (context, idx) {
                        final item = _items[idx];
                        return _GalleryCard(
                          item: item,
                          onOpen: () => _openEditor(item),
                          onShare: () =>
                              Share.shareXFiles([XFile(item.maskedPath)]),
                          onSave: () => _saveItemToPhotos(item),
                          onDelete: () => _deleteItem(item),
                        );
                      },
                    ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _topActionBtn({
    required IconData icon,
    required String tooltip,
    required VoidCallback onTap,
    bool primary = false,
  }) {
    return Tooltip(
      message: tooltip,
      child: Material(
        color: primary ? _ink : _surface,
        borderRadius: BorderRadius.circular(10),
        child: InkWell(
          borderRadius: BorderRadius.circular(10),
          onTap: onTap,
          child: Container(
            width: 38,
            height: 36,
            decoration: BoxDecoration(
              borderRadius: BorderRadius.circular(10),
              border: primary ? null : Border.all(color: _border),
            ),
            child: Icon(
              icon,
              size: 19,
              color: primary ? Colors.white : _ink,
            ),
          ),
        ),
      ),
    );
  }
}

class _GalleryCard extends StatelessWidget {
  const _GalleryCard({
    required this.item,
    required this.onOpen,
    required this.onShare,
    required this.onSave,
    required this.onDelete,
  });

  final HistoryItem item;
  final VoidCallback onOpen;
  final VoidCallback onShare;
  final VoidCallback onSave;
  final VoidCallback onDelete;

  @override
  Widget build(BuildContext context) {
    final file = File(item.maskedPath);
    return GestureDetector(
      onTap: onOpen,
      child: Container(
        decoration: BoxDecoration(
          color: _surface,
          borderRadius: BorderRadius.circular(12),
          border: Border.all(color: _border),
        ),
        clipBehavior: Clip.antiAlias,
        child: Stack(
          fit: StackFit.expand,
          children: [
            Padding(
              padding: const EdgeInsets.all(6),
              child: file.existsSync()
                  ? Image.file(file, fit: BoxFit.contain)
                  : const SizedBox.shrink(),
            ),
            // Compact corner pure-icon overlay pill
            Positioned(
              right: 6,
              bottom: 6,
              child: Container(
                height: 30,
                padding: const EdgeInsets.symmetric(horizontal: 2),
                decoration: BoxDecoration(
                  color: _barBg.withValues(alpha: 0.9),
                  borderRadius: BorderRadius.circular(8),
                ),
                child: Row(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    _miniIcon(Icons.ios_share_rounded, _wechatGreen, onShare),
                    _miniIcon(Icons.download_rounded, Colors.white70, onSave),
                    _miniIcon(Icons.delete_outline_rounded, _danger, onDelete),
                  ],
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _miniIcon(IconData icon, Color color, VoidCallback onTap) {
    return InkWell(
      borderRadius: BorderRadius.circular(6),
      onTap: onTap,
      child: SizedBox(
        width: 28,
        height: 28,
        child: Icon(icon, size: 15, color: color),
      ),
    );
  }
}
