# FLAC2USB — FLAC → USB-флешка для BBK DV611SI / FLAC → USB drive for BBK DV611SI

**Русский** | [**English**](#english)

---

## Русский

Настольная программа для Windows 10/11: берёт музыку из вашей FLAC-библиотеки, находит нужный
альбом или отдельную песню, показывает характеристики исходников и собирает **готовые файлы AVI
для просмотра с USB-флешки на DVD-плеере BBK DV611SI**. Никаких дисков, ISO и записи CD/DVD.
Полностью бесплатно, открытый исходный код, лицензия **GPL-3.0**.

![Главное окно FLAC2USB](docs/screenshot-main.png)

Тёмная тема оформления:

![FLAC2USB в тёмной теме](docs/screenshot-dark.png)

> **Проверено на реальном BBK DV611SI (21.12.2026).** На флешке, отформатированной в **FAT16**
> (раздел 2 ГБ, кластер 32 КБ), плеер успешно воспроизвёл **все три файла тестового набора**
> (LPCM, AC3, MP3) и **целый альбом** (Mac DeMarco — This Old Dog, AVI Xvid 720×576 + LPCM 48 кГц/16 бит).
> Основной режим **LPCM 1536 кбит/с (без потерь)** работает — используйте его.
> Для флешек больше 2 ГБ и других экземпляров плеера гарантии по-прежнему нет: сначала проверяйте
> «Тестовый набор 20 с». Подробности и цитаты из инструкции — в [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md).

### Возможности

* **Поиск по FLAC-библиотеке**: нечёткий поиск (опечатки, подстроки, латиница↔кириллица,
  `ё`=`е`), фильтры по исполнителю, альбому, названию, жанру, году, № диска и № трека.
  Показываются **все** найденные результаты, без ограничения в 300 штук.
* **Миниатюры обложек** в списке результатов: у каждого альбома/песни своя обложка — сначала
  встроенная в FLAC картинка конкретного альбома/трека, затем файл `cover.*`/`folder.*`/`front.*`
  в папке; если обложки нет — плитка с виниловой пластинкой. Это работает даже в общих папках,
  где лежат треки разных исполнителей и альбомов.
* **Светлая и тёмная темы**: переключатель в шапке окна или в «Настройках»; выбор сохраняется
  между запусками.
* **Сборка AVI**: MPEG-4 Part 2 (libxvid, FourCC `XVID`), 720×576, 25 кадров/с, yuv420p;
  статичный кадр с обложкой, названием трека, исполнителем, альбомом, годом и номером.
* **Режимы звука**: LPCM 48 кГц / 16 бит / стерео (1536 кбит/с, без потерь — по умолчанию),
  Dolby Digital AC3 448 кбит/с, MP3 320 кбит/с. Все — 48 кГц / стерео.
* **Проверка исходников**: целостность FLAC по MD5 из STREAMINFO, полная проверка готового AVI
  (`ffprobe` + полное декодирование), оценка размера и свободного места.
* **Повтор и пропуск готовых**: уже собранные файлы не перекодируются, если параметры совпадают;
  при смене режима или длительности пересобираются автоматически. «Повторить последнюю» повторяет
  прошлую сборку (включая тестовый набор).
* **Тестовый набор 20 с** — три коротких файла `_TEST_BBK` (LPCM, AC3, MP3) для проверки плеера.
* **Очистить флешку** — безопасное удаление всего содержимого выбранной съёмной флешки с
  подтверждением, сохранением FAT16 и метки диска (работает без прав администратора).
* **Ручной выбор папки** с альбомом, если тегов нет или альбома нет в библиотеке.
* **Поддержка Hi-Res**: 24 бит / 96 кГц / многоканальные / моно исходники приводятся к
  48 кГц / 16 бит / стерео через SoXr (28 бит) с дизерингом. Исходные FLAC не изменяются.
* **Ярлык на рабочем столе** и готовый `dist\FLAC2USB.exe` (Python и FFmpeg внутри).

### Скачать и запустить

1. Скачайте **`FLAC2USB.exe`** со страницы [Releases](../../releases/latest) (Windows 10/11 x64).
   Установка не нужна. Первый запуск может занять 10–20 секунд: EXE распаковывает встроенный
   FFmpeg во временную папку. Это нормально.
2. **Библиотека FLAC** → «Выбрать…» — укажите папку с музыкой (FLAC можно в подпапках).
3. Найдите альбом или песню через поиск/фильтры (или «Выбрать папку с альбомом вручную…»).
4. Проверьте список треков справа, выберите режим звука и папку вывода/флешку.
5. Нажмите **«Собрать для флешки»**. На флешку файлы пишутся в `BBK_USB\<Исполнитель - Альбом>\`.
6. На BBK DV611SI: вставьте флешку, нажмите **USB/DVD**, откройте `BBK_USB`, выберите альбом
   и запустите воспроизведение (или используйте «Играть папку»).

Первым делом на новом плеере/флешке нажмите **«Тестовый набор 20 с»** и проверьте, какой из трёх
файлов воспроизводится со звуком и картинкой; этот режим и выбирайте.

### Файловая система флешки — важно!

В инструкции BBK DV611SI (стр. 21) указано: поддерживается только **FAT**, а FAT32 и NTFS — нет.
Это означает **FAT16** (обычно флешки до 2 ГБ уже отформатированы в FAT16). Программа показывает
ФС выбранного диска, предупреждает о FAT32/NTFS/exFAT, не даёт начать сборку при нехватке места,
пишет каждый трек отдельным файлом (файлы > 2 ГБ на FAT16 не поддерживаются) и предупреждает,
если один файл может превысить 2 ГБ. Форматирование флешки программа **не выполняет** — это
уничтожает данные; отформатируйте флешку в FAT16 заранее (Windows: Проводник → Форматировать →
Файловая система: FAT; для 4–32 ГБ — Rufus/diskpart и т. п.).

### Режимы звука

| Режим | Кодек в AVI | Параметры | Потери | Когда использовать |
|---|---|---|---|---|
| **LPCM 1536 кбит/с** (по умолчанию) | `pcm_s16le` | 48 000 Гц, 16 бит, стерео | **нет** | Всегда, если BBK воспроизводит его |
| **Dolby Digital (AC3) 448 кбит/с** | `ac3` | 48 000 Гц, стерео, 448 кбит/с | есть | Если LPCM в AVI не звучит, а AC3 звучит |
| **MP3 320 кбит/с** | `libmp3lame` | 48 000 Гц, стерео, 320 кбит/с | есть | Резерв, если LPCM и AC3 не работают |

Во всех режимах видео одинаковое: **AVI, MPEG-4 Part 2 (libxvid, FourCC `XVID`), 720×576,
25 кадров/с, yuv420p**. Если обложки нет, рисуется заглушка с виниловой пластинкой.

В режиме LPCM FLAC декодируется без потерь; при необходимости выполняется преобразование
`aresample=resampler=soxr:precision=28:cheby=1:osr=48000:osf=s16:dither_method=triangular_hp`
(SoXr, 28 бит, срез Чебышёва, треугольный дизеринг со сдвигом ВЧ). Промежуточных сжатых файлов
нет — только финальный AVI с несжатым PCM. Для треков 48 кГц / 16 бит / стерео звук побитово
совпадает с исходным FLAC (проверено автотестом). В режимах AC3/MP3 используется то же
преобразование к 48 кГц / стерео, но финальное аудио сжимается с потерями.

### Где хранятся данные

Всё пользовательское — в `%LOCALAPPDATA%\FLAC2USB`:

| Путь | Что там |
|---|---|
| `settings.json` | библиотека, папка вывода, режим звука, тема, галочки, размер окна |
| `library_cache.json` | кэш просканированных FLAC (путь, mtime, размер, теги) |
| `logs\app.log` | общий журнал приложения |
| `work\` | рабочая папка: `frames\`, `work\logs\build_*.log`, `last_build.json` |

Исходные FLAC-файлы только читаются и никогда не изменяются.

### Сборка из исходников

Требования: Windows 10/11 x64, Python 3.11+ (проверено на 3.14) с `pip`, интернет — для установки
pip-пакетов и загрузки FFmpeg. Бинарники FFmpeg в репозиторий не входят из-за размера (~330 МБ):
скачайте сборку **BtbN `ffmpeg-master-latest-win64-gpl`** (нужны `libsoxr`, `libxvid`, `libmp3lame`,
AC3) с https://github.com/BtbN/FFmpeg-Builds/releases и положите `ffmpeg.exe`, `ffprobe.exe`,
`LICENSE.txt`, `README.txt` в `tools\ffmpeg\`. Либо задайте переменные окружения
`FLAC2USB_FFMPEG` и `FLAC2USB_FFPROBE` с полными путями к `.exe`.

```bat
scripts\setup.bat      :: установить зависимости из requirements.txt
scripts\run.bat        :: запустить программу из исходников
scripts\run_tests.bat  :: автотесты (синтетические FLAC во временной папке)
scripts\build.bat      :: собрать dist\FLAC2USB.exe и прогнать --selftest
```

Или вручную:

```powershell
python -m pip install -r requirements.txt
python main.py
python tests\run_tests.py
python tests\gui_build_test.py
python -m PyInstaller --noconfirm --clean FLAC2USB.spec
```

`FLAC2USB.spec` собирает один файл `dist\FLAC2USB.exe` (~190 МБ, в основном FFmpeg).
Дополнительные сведения: [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) — факты из инструкции
BBK DV611SI и разбор совместимости; `tools\ffmpeg\README.txt` — версия FFmpeg и её компоненты.

### Тесты

* `python tests\run_tests.py` — 91 проверка: сканирование, поиск/фильтры, 305 из 305 результатов,
  очистка флешки, MD5/целостность, LPCM/AC3/MP3, тестовый набор `_TEST_BBK`, Hi-Res/моно,
  побитовое совпадение LPCM с эталоном, неизменность исходников, отмена, манифест.
* `python tests\gui_build_test.py` — интеграционный GUI-тест (offscreen): выбор альбома, сборка,
  пропуск готовых, тестовый набор, переключение режима, имитация очистки флешки.
* `python tests\gui_screenshot.py` — снимки светлой/тёмной темы и проверки вёрстки, миниатюр и
  разных обложек альбомов из одной папки.

### Лицензия

Проект распространяется бесплатно под лицензией **GNU General Public License v3.0** — см. [LICENSE](LICENSE).
Используемые компоненты:

* **FFmpeg** (GPLv3) — сборка BtbN `ffmpeg-master-latest-win64-gpl`, версия
  N-130365-g34cdb7c1ee-20261220 (libsoxr, libxvid, libmp3lame, AC3).
* **PySide6 / Qt 6** — LGPLv3, https://www.qt.io/
* **Pillow** — HPND, https://python-pillow.org/
* **mutagen** — GPLv2+, https://mutagen.readthedocs.io/
* **PyInstaller** — GPLv2+ с исключением для сборки, https://pyinstaller.org/

Совместимость с BBK DV611SI проверена на конкретном экземпляре плеера и флешке; на других
устройствах сначала используйте «Тестовый набор 20 с».

---

<a id="english"></a>

## English

A desktop app for Windows 10/11 that takes music from your FLAC library, finds the album or single
track you want, shows the source audio parameters and builds **ready-to-play AVI files for a USB
flash drive on the BBK DV611SI DVD player**. No discs, ISOs or CD/DVD burning. Completely free and
open source under the **GPL-3.0** license.

Main window (screenshot above). Dark theme:

![FLAC2USB dark theme](docs/screenshot-dark.png)

> **Verified on a real BBK DV611SI (21.12.2026).** With a **FAT16** USB drive (2 GB partition,
> 32 KB clusters) the player successfully played **all three test files** (LPCM, AC3, MP3) and a
> **full album** (Mac DeMarco — This Old Dog, AVI Xvid 720×576 + LPCM 48 kHz/16-bit). The default
> **LPCM 1536 kbps (lossless)** mode works — use it. Larger drives and other player units are not
> guaranteed; always try **“Test set 20 s”** first. Details and quotes from the manual:
> [docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) (Russian).

### Features

* **FLAC library search**: fuzzy matching (typos, substrings, Latin↔Cyrillic, `ё`=`е`) and filters
  by artist, album, title, genre, year, disc and track number. **All** matching results are shown
  (no 300-item limit).
* **Cover thumbnails** in the results list: every album/song gets its own cover — first embedded
  FLAC artwork of that album/track, then `cover.*`/`folder.*`/`front.*` from its folder; otherwise a
  dark vinyl placeholder. Works even when many artists/albums share one folder.
* **Light and dark themes**: toggle in the header or in Settings; the choice is remembered.
* **AVI video**: MPEG-4 Part 2 (libxvid, FourCC `XVID`), 720×576, 25 fps, yuv420p; a static frame
  with album art, track title, artist, album, year and track number.
* **Audio modes**: LPCM 48 kHz / 16-bit / stereo (1536 kbps, lossless — default), Dolby Digital AC3
  448 kbps, MP3 320 kbps. All at 48 kHz / stereo.
* **Validation**: FLAC integrity via STREAMINFO MD5, full AVI verification (`ffprobe` + full decode),
  size estimate and free-space check before building.
* **Skip existing / repeat last**: finished AVI files are not re-encoded if parameters match; they
  are rebuilt when the audio mode or duration changes. “Repeat last” reruns the last build plan.
* **20-second test set** — three short files in `_TEST_BBK` (LPCM, AC3, MP3) to check your player.
* **Clear drive** — safely wipes the selected removable drive after confirmation, keeping FAT16 and
  the volume label (no admin rights required).
* **Manual folder picker** when tags are missing or an album is not in the library.
* **Hi-Res support**: 24-bit / 96 kHz / multichannel / mono sources are converted to 48 kHz / 16-bit
  / stereo using SoXr (28-bit precision) with dithering. Original FLAC files are never modified.
* **Desktop shortcut** and a standalone `dist\FLAC2USB.exe` with Python and FFmpeg bundled.

### Download and use

1. Download **`FLAC2USB.exe`** from [Releases](../../releases/latest) (Windows 10/11 x64). No
   installation needed. The first launch may take 10–20 seconds while the bundled FFmpeg is
   unpacked to a temporary folder.
2. **FLAC library** → “Browse…” and choose your music folder (FLAC files may be in subfolders).
3. Find an album or song using search/filters (or “Choose album folder manually…”).
4. Check the track list on the right, choose the audio mode and the output folder/USB drive.
5. Click **“Build for USB”**. Files are written to `BBK_USB\<Artist - Album>\` on the drive.
6. On the BBK DV611SI: insert the drive, press **USB/DVD**, open `BBK_USB`, pick an album and play
   it (or use the “Play folder” option).

On a new player/USB drive, first click **“Test set 20 s”** and check which of the three files plays
with picture and sound; use that audio mode for albums.

### USB drive file system — important

The BBK DV611SI manual (p. 21) says only **FAT** is supported; FAT32 and NTFS are not. This means
**FAT16** (USB drives up to 2 GB are usually formatted as FAT16 already). The app shows the selected
drive’s file system, warns about FAT32/NTFS/exFAT, refuses to start when free space is insufficient,
writes every track as a separate file (FAT16 has a 2 GB file limit) and warns if a single file could
exceed 2 GB. The app **never formats** a drive (formatting destroys data): prepare FAT16 beforehand
(Windows Explorer → Format → File system: FAT; for 4–32 GB use Rufus/diskpart etc.).

### Audio modes

| Mode | AVI codec | Parameters | Lossy? | When to use |
|---|---|---|---|---|
| **LPCM 1536 kbps** (default) | `pcm_s16le` | 48,000 Hz, 16-bit, stereo | **no** | Whenever BBK plays it |
| **Dolby Digital (AC3) 448 kbps** | `ac3` | 48,000 Hz, stereo, 448 kbps | yes | If LPCM has no sound but AC3 works |
| **MP3 320 kbps** | `libmp3lame` | 48,000 Hz, stereo, 320 kbps | yes | Fallback if LPCM and AC3 both fail |

Video is identical in every mode: **AVI, MPEG-4 Part 2 (libxvid, FourCC `XVID`), 720×576, 25 fps,
yuv420p**. Without cover art a vinyl placeholder is drawn.

In LPCM mode FLAC is decoded losslessly; when needed, resampling uses
`aresample=resampler=soxr:precision=28:cheby=1:osr=48000:osf=s16:dither_method=triangular_hp`
(SoXr, 28-bit precision, Chebyshev passband, triangular high-pass dither). No compressed intermediate
files are created — only the final AVI with uncompressed PCM. For 48 kHz / 16-bit / stereo tracks
the audio is bit-identical to the source FLAC (verified by an automated test). AC3/MP3 modes use the
same conversion to 48 kHz / stereo, followed by lossy encoding.

### Building from source

Requirements: Windows 10/11 x64, Python 3.11+ (tested on 3.14) with `pip`, internet access for pip
packages and FFmpeg. FFmpeg binaries are not committed because of their size (~330 MB): download the
**BtbN `ffmpeg-master-latest-win64-gpl`** build (needs `libsoxr`, `libxvid`, `libmp3lame`, AC3) from
https://github.com/BtbN/FFmpeg-Builds/releases and put `ffmpeg.exe`, `ffprobe.exe`, `LICENSE.txt`,
`README.txt` into `tools\ffmpeg\`. Alternatively set `FLAC2USB_FFMPEG` and `FLAC2USB_FFPROBE` to the
full `.exe` paths.

```powershell
python -m pip install -r requirements.txt
python main.py
python tests\run_tests.py
python tests\gui_build_test.py
python -m PyInstaller --noconfirm --clean FLAC2USB.spec
```

`FLAC2USB.spec` builds a single `dist\FLAC2USB.exe` (~190 MB, mostly FFmpeg). More details:
[docs/COMPATIBILITY.md](docs/COMPATIBILITY.md) (Russian) and `tools\ffmpeg\README.txt`.

### Tests

* `python tests\run_tests.py` — 91 checks: scanning, search/filters, all 305/305 results, drive
  clearing, MD5/integrity, LPCM/AC3/MP3, `_TEST_BBK` test set, Hi-Res/mono, bit-exact LPCM, source
  files untouched, cancellation, manifest.
* `python tests\gui_build_test.py` — headless GUI integration test: album selection, build, skip
  existing, test set, mode switch, simulated drive clearing.
* `python tests\gui_screenshot.py` — light/dark theme screenshots and checks for layout, thumbnails
  and distinct covers of different albums stored in one folder.

### License and credits

Free software under the **GNU General Public License v3.0** — see [LICENSE](LICENSE).

* **FFmpeg** (GPLv3) — BtbN `ffmpeg-master-latest-win64-gpl`, N-130365-g34cdb7c1ee-20261220
  (libsoxr, libxvid, libmp3lame, AC3).
* **PySide6 / Qt 6** — LGPLv3, https://www.qt.io/
* **Pillow** — HPND, https://python-pillow.org/
* **mutagen** — GPLv2+, https://mutagen.readthedocs.io/
* **PyInstaller** — GPLv2+ with a build exception, https://pyinstaller.org/

BBK DV611SI compatibility was verified on one specific player unit and USB drive; on other devices
start with the 20-second test set.
