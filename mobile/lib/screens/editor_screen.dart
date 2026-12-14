import 'dart:io';

import 'package:flutter/material.dart';
import 'package:gal/gal.dart';
import 'package:share_plus/share_plus.dart';

import '../ffi/masker_ffi.dart';
import '../models/mask_models.dart';
import '../services/history_store.dart';
import '../widgets/color_picker_sheet.dart';

const _barBg = Color(0xFF232529);
const _barBorder = Color(0xFF383B42);
const _barActive = Color(0xFF2C3E35);
const _barIcon = Color(0xFFDADDE3);
const _barIconDim = Color(0xFF6A707A);
const _wechatGreen = Color(0xFF07C160);

class EditorScreen extends StatefulWidget {
  const EditorScreen({super.key, required this.item});

  final HistoryItem item;

  @override
  State<EditorScreen> createState() => _EditorScreenState();
}

class _EditorScreenState extends State<EditorScreen> {
  late List<MaskBox> _boxes;
  late MaskStyle _style;
  late double _conf;

  final List<List<MaskBox>> _undoStack = [];
  int _nextManualId = 100000;
  int _renderNonce = 0;

  bool _rendering = false;
  bool _peekOriginal = false;
  bool _drawManualMode = false;
  bool _showTune = false;
  String? _flash;

  Offset? _dragStartImg;
  Offset? _dragCurImg;

  @override
  void initState() {
    super.initState();
    _boxes = widget.item.boxes.map((b) => b.copyWith()).toList();
    _style = widget.item.style.copyWith();
    _conf = widget.item.confThreshold;
    if (!File(widget.item.maskedPath).existsSync()) {
      _reRender();
    }
  }

  void _pushUndo() {
    _undoStack.add(_boxes.map((b) => b.copyWith()).toList());
    if (_undoStack.length > 25) _undoStack.removeAt(0);
  }

  void _undo() {
    if (_undoStack.isEmpty) return;
    setState(() {
      _boxes = _undoStack.removeLast();
    });
    _reRender();
  }

  void _showFlash(String msg) {
    setState(() => _flash = msg);
    Future.delayed(const Duration(milliseconds: 1400), () {
      if (mounted && _flash == msg) {
        setState(() => _flash = null);
      }
    });
  }

  Future<void> _reRender() async {
    setState(() => _rendering = true);
    try {
      await MaskerFfiService.instance.renderFile(
        origPath: widget.item.origPath,
        outPath: widget.item.maskedPath,
        boxes: _boxes,
        style: _style,
        confThreshold: _conf,
      );
      widget.item.boxes = _boxes.map((b) => b.copyWith()).toList();
      widget.item.style = _style.copyWith();
      widget.item.confThreshold = _conf;
      await HistoryStore.instance.saveMeta(widget.item);
      await HistoryStore.instance.saveDefaultStyle(_style);
      await HistoryStore.instance.saveDefaultConf(_conf);

      // Evict stale image cache entry for the overwritten masked PNG
      final provider = FileImage(File(widget.item.maskedPath));
      await provider.evict();
    } catch (e) {
      _showFlash('渲染失败');
    } finally {
      if (mounted) {
        setState(() {
          _rendering = false;
          _renderNonce++;
        });
      }
    }
  }

  Future<void> _saveToPhotos() async {
    try {
      final hasAccess = await Gal.hasAccess(toAlbum: false);
      if (!hasAccess) {
        final granted = await Gal.requestAccess(toAlbum: false);
        if (!granted) {
          _showFlash('未授予相册写入权限');
          return;
        }
      }
      await Gal.putImage(widget.item.maskedPath);
      _showFlash('✓ 已存相册');
    } catch (e) {
      _showFlash('保存失败: $e');
    }
  }

  Future<void> _shareMasked() async {
    await Share.shareXFiles([XFile(widget.item.maskedPath)]);
  }

  Rect _fitImageRect(Size viewport) {
    final iw = widget.item.width.toDouble().clamp(1.0, 1e9);
    final ih = widget.item.height.toDouble().clamp(1.0, 1e9);
    final scale = (viewport.width / iw).clamp(0.0, double.infinity);
    final scaleY = (viewport.height / ih).clamp(0.0, double.infinity);
    final s = scale < scaleY ? scale : scaleY;
    final dw = iw * s;
    final dh = ih * s;
    return Rect.fromLTWH(
      (viewport.width - dw) * 0.5,
      (viewport.height - dh) * 0.5,
      dw,
      dh,
    );
  }

  Offset _screenToImg(Offset local, Rect imgRect) {
    final x = ((local.dx - imgRect.left) / imgRect.width) * widget.item.width;
    final y = ((local.dy - imgRect.top) / imgRect.height) * widget.item.height;
    return Offset(
      x.clamp(0.0, widget.item.width.toDouble()),
      y.clamp(0.0, widget.item.height.toDouble()),
    );
  }

  int? _hitBox(Offset imgPt) {
    for (int i = _boxes.length - 1; i >= 0; i--) {
      final b = _boxes[i];
      if (b.cls != MaskClass.manual && b.score < _conf) continue;
      if (imgPt.dx >= b.rect[0] - 12 &&
          imgPt.dx <= b.rect[2] + 12 &&
          imgPt.dy >= b.rect[1] - 12 &&
          imgPt.dy <= b.rect[3] + 12) {
        return i;
      }
    }
    return null;
  }

  void _onTapCanvas(Offset local, Rect imgRect) {
    if (!imgRect.contains(local)) {
      if (_showTune) setState(() => _showTune = false);
      return;
    }
    final pt = _screenToImg(local, imgRect);
    final idx = _hitBox(pt);
    if (idx != null) {
      _pushUndo();
      setState(() {
        _boxes[idx].enabled = !_boxes[idx].enabled;
        _showTune = false;
      });
      _reRender();
    } else if (_showTune) {
      setState(() => _showTune = false);
    }
  }

  void _onLongPressCanvas(Offset local, Rect imgRect) {
    if (!imgRect.contains(local)) return;
    final pt = _screenToImg(local, imgRect);
    final idx = _hitBox(pt);
    if (idx != null && _boxes[idx].cls == MaskClass.manual) {
      _pushUndo();
      setState(() => _boxes.removeAt(idx));
      _reRender();
    }
  }

  @override
  Widget build(BuildContext context) {
    final displayPath =
        _peekOriginal ? widget.item.origPath : widget.item.maskedPath;

    return Scaffold(
      backgroundColor: const Color(0xFF141619),
      body: SafeArea(
        child: Stack(
          children: [
            // Full-bleed interactive image canvas
            Positioned.fill(
              bottom: 72,
              child: LayoutBuilder(
                builder: (context, constraints) {
                  final vp = Size(constraints.maxWidth, constraints.maxHeight);
                  final imgRect = _fitImageRect(vp);

                  Widget canvas = GestureDetector(
                    behavior: HitTestBehavior.opaque,
                    onTapUp: (d) => _onTapCanvas(d.localPosition, imgRect),
                    onLongPressStart: (d) =>
                        _onLongPressCanvas(d.localPosition, imgRect),
                    onPanStart: _drawManualMode
                        ? (d) {
                            if (imgRect.contains(d.localPosition)) {
                              setState(() {
                                _showTune = false;
                                _dragStartImg =
                                    _screenToImg(d.localPosition, imgRect);
                                _dragCurImg = _dragStartImg;
                              });
                            }
                          }
                        : null,
                    onPanUpdate: _drawManualMode
                        ? (d) {
                            if (_dragStartImg != null) {
                              setState(() {
                                _dragCurImg =
                                    _screenToImg(d.localPosition, imgRect);
                              });
                            }
                          }
                        : null,
                    onPanEnd: _drawManualMode
                        ? (_) {
                            final a = _dragStartImg;
                            final b = _dragCurImg;
                            setState(() {
                              _dragStartImg = null;
                              _dragCurImg = null;
                            });
                            if (a != null && b != null) {
                              final x1 = a.dx < b.dx ? a.dx : b.dx;
                              final x2 = a.dx > b.dx ? a.dx : b.dx;
                              final y1 = a.dy < b.dy ? a.dy : b.dy;
                              final y2 = a.dy > b.dy ? a.dy : b.dy;
                              if ((x2 - x1) >= 12 && (y2 - y1) >= 12) {
                                _pushUndo();
                                _nextManualId++;
                                _boxes.add(MaskBox(
                                  id: _nextManualId,
                                  cls: MaskClass.manual,
                                  rect: [x1, y1, x2, y2],
                                  score: 1.0,
                                  enabled: true,
                                ));
                                _reRender();
                              }
                            }
                          }
                        : null,
                    child: Stack(
                      children: [
                        Positioned.fromRect(
                          rect: imgRect,
                          child: Image.file(
                            File(displayPath),
                            key: ValueKey('$displayPath-$_renderNonce'),
                            fit: BoxFit.fill,
                            gaplessPlayback: true,
                          ),
                        ),
                        if (_dragStartImg != null && _dragCurImg != null)
                          Positioned.fill(
                            child: CustomPaint(
                              painter: _ManualDragPainter(
                                imgRect: imgRect,
                                imgW: widget.item.width.toDouble(),
                                imgH: widget.item.height.toDouble(),
                                a: _dragStartImg!,
                                b: _dragCurImg!,
                              ),
                            ),
                          ),
                      ],
                    ),
                  );

                  if (_drawManualMode) {
                    return canvas;
                  }
                  return InteractiveViewer(
                    minScale: 1.0,
                    maxScale: 5.0,
                    child: canvas,
                  );
                },
              ),
            ),

            // Top-left back button + top-right minimal flash pill
            Positioned(
              top: 10,
              left: 12,
              child: _floatingIconCircle(
                icon: Icons.arrow_back_ios_new_rounded,
                onTap: () => Navigator.of(context).pop(true),
              ),
            ),
            if (_flash != null || _rendering)
              Positioned(
                top: 12,
                right: 14,
                child: Container(
                  padding:
                      const EdgeInsets.symmetric(horizontal: 10, vertical: 5),
                  decoration: BoxDecoration(
                    color: _barBg.withValues(alpha: 0.92),
                    borderRadius: BorderRadius.circular(8),
                    border: Border.all(color: _barBorder),
                  ),
                  child: Text(
                    _flash ?? '…',
                    style: const TextStyle(color: _wechatGreen, fontSize: 12),
                  ),
                ),
              ),

            // Compact floating tune strip (Mosaic granularity 12..56 + grayscale 0..100% + sensitivity)
            if (_showTune)
              Positioned(
                left: 16,
                right: 16,
                bottom: 72,
                child: _buildTunePopover(),
              ),

            // Bottom WeChat-style pure-icon toolbar
            Positioned(
              left: 10,
              right: 10,
              bottom: 10,
              child: _buildBottomBar(),
            ),
          ],
        ),
      ),
    );
  }

  Widget _floatingIconCircle({
    required IconData icon,
    required VoidCallback onTap,
  }) {
    return Material(
      color: _barBg.withValues(alpha: 0.88),
      shape: const CircleBorder(side: BorderSide(color: _barBorder)),
      child: InkWell(
        customBorder: const CircleBorder(),
        onTap: onTap,
        child: SizedBox(
          width: 38,
          height: 38,
          child: Icon(icon, size: 17, color: _barIcon),
        ),
      ),
    );
  }

  Widget _buildBottomBar() {
    return Container(
      height: 52,
      padding: const EdgeInsets.symmetric(horizontal: 6),
      decoration: BoxDecoration(
        color: _barBg,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: _barBorder),
        boxShadow: const [
          BoxShadow(color: Colors.black54, blurRadius: 16, offset: Offset(0, 6)),
        ],
      ),
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(
          children: [
            _modeBtn(RedactMode.mosaic, Icons.grid_on_rounded, '马赛克'),
            _modeBtn(RedactMode.colorBlock, Icons.grid_view_rounded, '大色块'),
            _modeBtn(RedactMode.frosted, Icons.grain_rounded, '毛玻璃'),
            _modeBtn(RedactMode.blur, Icons.blur_on_rounded, '模糊'),
            _modeBtn(RedactMode.solid, Icons.square_rounded, '纯色'),
            _divider(),
            _barBtn(
              icon: Icons.person_outline_rounded,
              color: _style.maskAvatar ? _wechatGreen : _barIconDim,
              tooltip: '头像',
              onTap: () {
                setState(() => _style.maskAvatar = !_style.maskAvatar);
                _reRender();
              },
            ),
            _barBtn(
              icon: Icons.title_rounded,
              color: _style.maskUsername ? _wechatGreen : _barIconDim,
              tooltip: '用户名',
              onTap: () {
                setState(() => _style.maskUsername = !_style.maskUsername);
                _reRender();
              },
            ),
            _barBtn(
              icon: Icons.crop_free_rounded,
              color: _drawManualMode ? _wechatGreen : _barIcon,
              active: _drawManualMode,
              tooltip: '手动框选补码',
              onTap: () => setState(() => _drawManualMode = !_drawManualMode),
            ),
            GestureDetector(
              onTapDown: (_) => setState(() => _peekOriginal = true),
              onTapUp: (_) => setState(() => _peekOriginal = false),
              onTapCancel: () => setState(() => _peekOriginal = false),
              child: SizedBox(
                width: 38,
                height: 38,
                child: Icon(
                  Icons.visibility_outlined,
                  size: 20,
                  color: _peekOriginal ? _wechatGreen : _barIcon,
                ),
              ),
            ),
            _barBtn(
              icon: Icons.tune_rounded,
              color: _showTune ? _wechatGreen : _barIcon,
              active: _showTune,
              tooltip: '粒度 / 灰度',
              onTap: () => setState(() => _showTune = !_showTune),
            ),
            _divider(),
            _barBtn(
              icon: Icons.undo_rounded,
              color: _undoStack.isNotEmpty ? _barIcon : _barIconDim,
              tooltip: '撤销',
              onTap: _undoStack.isNotEmpty ? _undo : null,
            ),
            _barBtn(
              icon: Icons.download_rounded,
              color: _barIcon,
              tooltip: '存相册',
              onTap: _saveToPhotos,
            ),
            _barBtn(
              icon: Icons.ios_share_rounded,
              color: _wechatGreen,
              tooltip: '分享',
              onTap: _shareMasked,
            ),
          ],
        ),
      ),
    );
  }

  Widget _modeBtn(RedactMode mode, IconData icon, String tip) {
    final active = _style.mode == mode;
    return _barBtn(
      icon: icon,
      color: active ? _wechatGreen : _barIcon,
      active: active,
      tooltip: tip,
      onTap: () {
        if (active) {
          setState(() => _showTune = !_showTune);
        } else {
          setState(() => _style.mode = mode);
          _reRender();
        }
      },
    );
  }

  Widget _barBtn({
    required IconData icon,
    required Color color,
    required String tooltip,
    bool active = false,
    VoidCallback? onTap,
  }) {
    return Tooltip(
      message: tooltip,
      child: InkWell(
        borderRadius: BorderRadius.circular(8),
        onTap: onTap,
        child: Container(
          width: 38,
          height: 38,
          decoration: BoxDecoration(
            color: active ? _barActive : Colors.transparent,
            borderRadius: BorderRadius.circular(8),
          ),
          child: Icon(icon, size: 20, color: color),
        ),
      ),
    );
  }

  Widget _divider() => Container(
        width: 1,
        height: 20,
        margin: const EdgeInsets.symmetric(horizontal: 4),
        color: const Color(0xFF3E4148),
      );

  Widget _buildTunePopover() {
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 14, vertical: 10),
      decoration: BoxDecoration(
        color: _barBg.withValues(alpha: 0.96),
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: _barBorder),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (_style.mode == RedactMode.mosaic) ...[
            _sliderRow(
              label: '粒度',
              valueText: '${_style.mosaicSize}',
              value: _style.mosaicSize.toDouble().clamp(12, 56),
              min: 12,
              max: 56,
              onChanged: (v) => setState(() => _style.mosaicSize = v.round()),
              onChangeEnd: (_) => _reRender(),
            ),
            _sliderRow(
              label: '灰度',
              valueText: '${(_style.mosaicGray * 100).round()}%',
              value: _style.mosaicGray.clamp(0, 1),
              min: 0,
              max: 1,
              onChanged: (v) => setState(() => _style.mosaicGray = v),
              onChangeEnd: (_) => _reRender(),
            ),
          ] else if (_style.mode == RedactMode.colorBlock) ...[
            _sliderRow(
              label: '格数',
              valueText: '${_style.colorBlockGrid}×${_style.colorBlockGrid}',
              value: _style.colorBlockGrid.toDouble().clamp(2, 4),
              min: 2,
              max: 4,
              onChanged: (v) => setState(() => _style.colorBlockGrid = v.round()),
              onChangeEnd: (_) => _reRender(),
            ),
          ] else if (_style.mode == RedactMode.frosted || _style.mode == RedactMode.blur) ...[
            _sliderRow(
              label: '强度',
              valueText: _style.blurSigma.toStringAsFixed(0),
              value: _style.blurSigma.clamp(4, 24),
              min: 4,
              max: 24,
              onChanged: (v) => setState(() => _style.blurSigma = v),
              onChangeEnd: (_) => _reRender(),
            ),
          ] else ...[
            Row(
              children: [
                const Text('颜色', style: TextStyle(color: _barIcon, fontSize: 12)),
                const SizedBox(width: 12),
                for (final col in const [
                  [22, 24, 28, 255],
                  [130, 136, 146, 255],
                  [236, 238, 242, 255],
                  [7, 193, 96, 255],
                ])
                  GestureDetector(
                    onTap: () {
                      setState(() => _style.solidColor = List<int>.from(col));
                      _reRender();
                    },
                    child: Container(
                      width: 24,
                      height: 24,
                      margin: const EdgeInsets.only(right: 9),
                      decoration: BoxDecoration(
                        shape: BoxShape.circle,
                        color: Color.fromARGB(255, col[0], col[1], col[2]),
                        border: Border.all(
                          color: _style.solidColor[0] == col[0] &&
                                  _style.solidColor[1] == col[1] &&
                                  _style.solidColor[2] == col[2]
                              ? _wechatGreen
                              : _barBorder,
                          width: 2,
                        ),
                      ),
                    ),
                  ),
                GestureDetector(
                  onTap: () async {
                    final picked = await showColorPalettePicker(
                      context,
                      _style.solidColor,
                    );
                    if (picked != null && mounted) {
                      setState(() => _style.solidColor = picked);
                      _reRender();
                    }
                  },
                  child: Container(
                    width: 26,
                    height: 26,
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
                    child: const Icon(Icons.palette_outlined, size: 14, color: Colors.white),
                  ),
                ),
              ],
            ),
            const SizedBox(height: 6),
          ],
          Row(
            children: [
              Expanded(
                child: _sliderRow(
                  label: '灵敏',
                  valueText: '${((1.0 - _conf) * 100).round()}',
                  value: (1.0 - _conf).clamp(0.25, 0.85),
                  min: 0.25,
                  max: 0.85,
                  onChanged: (v) => setState(() => _conf = (1.0 - v).clamp(0.15, 0.75)),
                  onChangeEnd: (_) => _reRender(),
                ),
              ),
              IconButton(
                icon: const Icon(Icons.refresh_rounded, size: 18, color: _barIconDim),
                tooltip: '重置框',
                onPressed: () {
                  _pushUndo();
                  setState(() {
                    _boxes.removeWhere((b) => b.cls == MaskClass.manual);
                    for (final b in _boxes) {
                      b.enabled = true;
                    }
                  });
                  _reRender();
                },
              ),
            ],
          ),
        ],
      ),
    );
  }

  Widget _sliderRow({
    required String label,
    required String valueText,
    required double value,
    required double min,
    required double max,
    required ValueChanged<double> onChanged,
    required ValueChanged<double> onChangeEnd,
  }) {
    return Row(
      children: [
        SizedBox(
          width: 30,
          child: Text(label, style: const TextStyle(color: _barIcon, fontSize: 12)),
        ),
        Expanded(
          child: SliderTheme(
            data: SliderTheme.of(context).copyWith(
              activeTrackColor: _wechatGreen,
              inactiveTrackColor: const Color(0xFF3A3D45),
              thumbColor: Colors.white,
              thumbShape: const RoundSliderThumbShape(enabledThumbRadius: 7),
              trackHeight: 3,
              overlayShape: const RoundSliderOverlayShape(overlayRadius: 14),
            ),
            child: Slider(
              value: value,
              min: min,
              max: max,
              onChanged: onChanged,
              onChangeEnd: onChangeEnd,
            ),
          ),
        ),
        SizedBox(
          width: 36,
          child: Text(
            valueText,
            textAlign: TextAlign.right,
            style: const TextStyle(color: _barIconDim, fontSize: 11.5),
          ),
        ),
      ],
    );
  }
}

class _ManualDragPainter extends CustomPainter {
  _ManualDragPainter({
    required this.imgRect,
    required this.imgW,
    required this.imgH,
    required this.a,
    required this.b,
  });

  final Rect imgRect;
  final double imgW;
  final double imgH;
  final Offset a;
  final Offset b;

  Offset _toScreen(Offset pt) => Offset(
        imgRect.left + (pt.dx / imgW) * imgRect.width,
        imgRect.top + (pt.dy / imgH) * imgRect.height,
      );

  @override
  void paint(Canvas canvas, Size size) {
    final rect = Rect.fromPoints(_toScreen(a), _toScreen(b));
    canvas.drawRect(
      rect,
      Paint()..color = _wechatGreen.withValues(alpha: 0.18),
    );
    canvas.drawRect(
      rect,
      Paint()
        ..color = _wechatGreen
        ..style = PaintingStyle.stroke
        ..strokeWidth = 2.0,
    );
  }

  @override
  bool shouldRepaint(covariant _ManualDragPainter old) =>
      old.a != a || old.b != b;
}
