FFmpeg для FLAC2USB
===================

В этой папке лежат статические сборки FFmpeg и FFprobe для Windows x64,
собранные проектом BtbN (https://github.com/BtbN/FFmpeg-Builds), ветка
ffmpeg-master-latest-win64-gpl (GPLv3).

Версия из ffmpeg -version:
  ffmpeg version N-130365-g34cdb7c1ee-20261220
  built with gcc 16.2.0
  --enable-gpl --enable-version3 ... --enable-libsoxr --enable-libxvid
  --enable-libmp3lame --enable-libfontconfig ...

Почему именно эта сборка:
  * libxvid      — видеокодек MPEG-4 Part 2 с FourCC XVID (как требует BBK DV611SI);
  * libsoxr      — высококачественный ресемплинг 44,1/96 кГц → 48 кГц (SoXr, точность 28 бит);
  * libmp3lame   — резервный режим MP3 320 кбит/с;
  * встроенный AC3-кодер — резервный режим Dolby Digital 448 кбит/с.

FFmpeg распространяется по лицензии GPLv3 (полный текст — LICENSE.txt).
Исходные коды FFmpeg: https://ffmpeg.org / https://github.com/FFmpeg/FFmpeg
Сборки BtbN: https://github.com/BtbN/FFmpeg-Builds

Программе нужны оба файла: ffmpeg.exe и ffprobe.exe. При сборке EXE они
упаковываются внутрь FLAC2USB.exe и извлекаются во временную папку при запуске.

Примечание: если в системе уже установлен свой FFmpeg, его можно указать
переменными окружения FLAC2USB_FFMPEG и FLAC2USB_FFPROBE (путь к .exe).
