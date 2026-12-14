import 'dart:async';
import 'dart:convert';
import 'dart:ffi' as ffi;
import 'dart:io';
import 'dart:isolate';

import 'package:ffi/ffi.dart';
import 'package:flutter/services.dart';
import 'package:path_provider/path_provider.dart';

import '../models/mask_models.dart';

// ---------------------------------------------------------------------------
// Raw C-ABI signatures matching `app/crates/masker-ffi/include/masker_ffi.h`
// ---------------------------------------------------------------------------

typedef _CreateNative = ffi.Pointer<ffi.Void> Function(
  ffi.Pointer<Utf8>,
  ffi.Pointer<ffi.Pointer<Utf8>>,
);
typedef _CreateDart = ffi.Pointer<ffi.Void> Function(
  ffi.Pointer<Utf8>,
  ffi.Pointer<ffi.Pointer<Utf8>>,
);

typedef _FreeNative = ffi.Void Function(ffi.Pointer<ffi.Void>);
typedef _FreeDart = void Function(ffi.Pointer<ffi.Void>);

typedef _DetectNative = ffi.Pointer<Utf8> Function(
  ffi.Pointer<ffi.Void>,
  ffi.Pointer<Utf8>,
  ffi.Bool,
);
typedef _DetectDart = ffi.Pointer<Utf8> Function(
  ffi.Pointer<ffi.Void>,
  ffi.Pointer<Utf8>,
  bool,
);

typedef _RenderNative = ffi.Pointer<Utf8> Function(
  ffi.Pointer<Utf8>,
  ffi.Pointer<Utf8>,
  ffi.Pointer<Utf8>,
  ffi.Pointer<Utf8>,
  ffi.Float,
);
typedef _RenderDart = ffi.Pointer<Utf8> Function(
  ffi.Pointer<Utf8>,
  ffi.Pointer<Utf8>,
  ffi.Pointer<Utf8>,
  ffi.Pointer<Utf8>,
  double,
);

typedef _StrFreeNative = ffi.Void Function(ffi.Pointer<Utf8>);
typedef _StrFreeDart = void Function(ffi.Pointer<Utf8>);

class _Bindings {
  _Bindings(ffi.DynamicLibrary lib)
      : create = lib.lookupFunction<_CreateNative, _CreateDart>('masker_engine_create'),
        free = lib.lookupFunction<_FreeNative, _FreeDart>('masker_engine_free'),
        detect = lib.lookupFunction<_DetectNative, _DetectDart>('masker_detect_file'),
        render = lib.lookupFunction<_RenderNative, _RenderDart>('masker_render_file'),
        strFree = lib.lookupFunction<_StrFreeNative, _StrFreeDart>('masker_string_free');

  final _CreateDart create;
  final _FreeDart free;
  final _DetectDart detect;
  final _RenderDart render;
  final _StrFreeDart strFree;

  static ffi.DynamicLibrary openLibrary() {
    if (Platform.isAndroid) {
      return ffi.DynamicLibrary.open('libmasker_ffi.so');
    }
    if (Platform.isIOS) {
      return ffi.DynamicLibrary.process();
    }
    if (Platform.isMacOS) {
      return ffi.DynamicLibrary.open('libmasker_ffi.dylib');
    }
    if (Platform.isWindows) {
      return ffi.DynamicLibrary.open('masker_ffi.dll');
    }
    return ffi.DynamicLibrary.open('libmasker_ffi.so');
  }
}

/// Persistent background Isolate owning the Rust `MaskerEngine` handle so ONNX
/// inference and pixel redaction never block Flutter's UI thread.
class MaskerFfiService {
  MaskerFfiService._();
  static final MaskerFfiService instance = MaskerFfiService._();

  static const _assetModel = 'assets/models/yolox_tiny_masker_int8.onnx';

  SendPort? _workerSend;
  bool _ready = false;
  String? _initError;

  bool get isReady => _ready;
  String? get initError => _initError;

  Future<void> init() async {
    if (_ready) return;
    try {
      final modelPath = await _extractModelAsset();
      final readyPort = ReceivePort();
      await Isolate.spawn(_workerMain, [readyPort.sendPort, modelPath]);
      final first = await readyPort.first;
      readyPort.close();
      if (first is SendPort) {
        _workerSend = first;
        _ready = true;
        _initError = null;
      } else {
        _initError = first.toString();
      }
    } catch (e) {
      _initError = e.toString();
    }
  }

  Future<String> _extractModelAsset() async {
    final dir = await getApplicationSupportDirectory();
    final outFile = File('${dir.path}/yolox_tiny_masker_int8_v4.onnx');
    if (await outFile.exists() && await outFile.length() > 1024 * 1024) {
      return outFile.path;
    }
    final data = await rootBundle.load(_assetModel);
    await outFile.writeAsBytes(
      data.buffer.asUint8List(data.offsetInBytes, data.lengthInBytes),
      flush: true,
    );
    return outFile.path;
  }

  Future<DetectResult> detectFile(String imgPath, {bool slice2d = true}) async {
    final port = _workerSend;
    if (port == null) {
      throw StateError(_initError ?? 'Masker engine not initialized');
    }
    final rp = ReceivePort();
    port.send({
      'op': 'detect',
      'imgPath': imgPath,
      'slice2d': slice2d,
      'reply': rp.sendPort,
    });
    final resp = await rp.first as Map<String, dynamic>;
    rp.close();
    if (resp['ok'] != true) {
      throw Exception(resp['error'] ?? 'detect failed');
    }
    final boxes = (resp['boxes'] as List)
        .map((e) => MaskBox.fromJson(e as Map<String, dynamic>))
        .toList();
    return DetectResult(
      width: (resp['width'] as num).toInt(),
      height: (resp['height'] as num).toInt(),
      elapsedMs: (resp['elapsed_ms'] as num).toDouble(),
      boxes: boxes,
    );
  }

  Future<void> renderFile({
    required String origPath,
    required String outPath,
    required List<MaskBox> boxes,
    required MaskStyle style,
    required double confThreshold,
  }) async {
    final port = _workerSend;
    if (port == null) {
      throw StateError(_initError ?? 'Masker engine not initialized');
    }
    final rp = ReceivePort();
    port.send({
      'op': 'render',
      'origPath': origPath,
      'outPath': outPath,
      'boxesJson': jsonEncode(boxes.map((b) => b.toJson()).toList()),
      'styleJson': style.encode(),
      'conf': confThreshold,
      'reply': rp.sendPort,
    });
    final resp = await rp.first as Map<String, dynamic>;
    rp.close();
    if (resp['ok'] != true) {
      throw Exception(resp['error'] ?? 'render failed');
    }
  }

  static void _workerMain(List<dynamic> initArgs) {
    final SendPort mainReady = initArgs[0] as SendPort;
    final String modelPath = initArgs[1] as String;

    late final _Bindings api;
    try {
      api = _Bindings(_Bindings.openLibrary());
    } catch (e) {
      mainReady.send('FFI load error: $e');
      return;
    }

    final cModel = modelPath.toNativeUtf8();
    final errPtr = calloc<ffi.Pointer<Utf8>>();
    final handle = api.create(cModel, errPtr);
    calloc.free(cModel);

    if (handle == ffi.nullptr) {
      final errStr = errPtr.value != ffi.nullptr
          ? errPtr.value.toDartString()
          : 'unknown model load error';
      if (errPtr.value != ffi.nullptr) api.strFree(errPtr.value);
      calloc.free(errPtr);
      mainReady.send(errStr);
      return;
    }
    calloc.free(errPtr);

    final inbox = ReceivePort();
    mainReady.send(inbox.sendPort);

    inbox.listen((msg) {
      if (msg is! Map) return;
      final SendPort reply = msg['reply'] as SendPort;
      final String op = msg['op'] as String;

      if (op == 'detect') {
        final cPath = (msg['imgPath'] as String).toNativeUtf8();
        final outPtr = api.detect(handle, cPath, msg['slice2d'] as bool);
        calloc.free(cPath);
        final raw = outPtr.toDartString();
        api.strFree(outPtr);
        reply.send(jsonDecode(raw) as Map<String, dynamic>);
      } else if (op == 'render') {
        final cOrig = (msg['origPath'] as String).toNativeUtf8();
        final cOut = (msg['outPath'] as String).toNativeUtf8();
        final cBoxes = (msg['boxesJson'] as String).toNativeUtf8();
        final cStyle = (msg['styleJson'] as String).toNativeUtf8();
        final outPtr = api.render(
          cOrig,
          cOut,
          cBoxes,
          cStyle,
          (msg['conf'] as num).toDouble(),
        );
        calloc.free(cOrig);
        calloc.free(cOut);
        calloc.free(cBoxes);
        calloc.free(cStyle);
        final raw = outPtr.toDartString();
        api.strFree(outPtr);
        reply.send(jsonDecode(raw) as Map<String, dynamic>);
      }
    });
  }
}
