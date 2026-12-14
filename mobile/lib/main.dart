import 'package:flutter/material.dart';

import 'screens/gallery_screen.dart';

void main() {
  WidgetsFlutterBinding.ensureInitialized();
  runApp(const AvatarMaskerApp());
}

class AvatarMaskerApp extends StatelessWidget {
  const AvatarMaskerApp({super.key});

  @override
  Widget build(BuildContext context) {
    return MaterialApp(
      title: '打码助手',
      debugShowCheckedModeBanner: false,
      theme: ThemeData(
        useMaterial3: true,
        colorSchemeSeed: const Color(0xFF07C160),
        scaffoldBackgroundColor: const Color(0xFFF4F5F7),
      ),
      home: const GalleryScreen(),
    );
  }
}
