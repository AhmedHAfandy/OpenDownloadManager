# تقرير التسليم 1.3.3 — فحص أرشيف 1.3.2 وسبب عدم ظهور التحديثات في المستودع

## 1) الخلاصة (ما فحصتُه فعلًا)
- **الأرشيف `OpenDownloadManager-Phase1.3.2.zip` الذي سلّمتُه يحتوي فعليًا على التحديثات الأربعة.** فتحتُ الملف نفسه من مجلد التسليم (بصمته `cab9bd98…2a96` تطابق ما أعلنتُه) وقرأتُ منه الملفين: كل `uses:` (10 استخدامات) مثبَّت بـ SHA من 40 خانة، لا وسم متحرك واحد، والمانيفست `OK`.
- **ما رأيتَه في المستودع (`checkout@v4` و`setup-python@v5` و`upload-artifact@v4` و`action-gh-release@v2` بصيغة الوسم) يطابق ملفات الإصدار 1.0 حصرًا.** في سجل إصداراتي فقط `v0.1.0-phase1` يحمل هذه الصيغ الأربع؛ كل إصدار بعده (1.1، 1.2، 1.3، 1.3.1، 1.3.2) مثبَّت بـ SHA مع تعليق الوسم. فمن المرجَّح جدًا أن `.github/workflows` في المستودع عند `62d1a73` هي ملفات 1.0 لم تُستبدل.
- **لا أستطيع الوصول إلى مستودعك**، فلم أقارن مع commit `62d1a73` مباشرة (البند 3 من طلبك). قارنتُ بدلًا من ذلك مع **كل** إصداراتي، والمقارنة الدقيقة تتم عندك بالأمرين في القسم 4.

## 2) سبب عدم وصول التعديلات: ما هو مرجَّح وما هو غير مؤكَّد
**الأرجح (A): مجلد `.github` المخفي لم يُرفع/لم يستبدل القديم عند رفع الإصدارات اللاحقة**، بينما رُفعت المجلدات المرئية (`src`, `tests`). يدعم ذلك: أن اختباراتك على Windows/Linux في الجولات السابقة كانت من إصدارات 1.1–1.3 (أي الكود والاختبارات حُدِّثت) بينما workflows بقيت 1.0 — وهذا ما يحدث عادةً حين تُستثنى المجلدات المخفية (مدير الملفات، أو "تحديد الكل"، أو أدوات الضغط، أو السحب والإفلات). **هذا استنتاج من الأدلة وليس إثباتًا.**
بدائل أخرى لا أستطيع استبعادها دون رؤية مستودعك: (B) الرفع تم لفرع غير الافتراضي أو لم يُعتمد (commit) بعد؛ (C) فُحص commit قديم أو فرع آخر.
**كيف تميّز بينها (دقيقتان):** في نسخة مستنسخة من مستودعك نفّذ:
```
git show 62d1a73:src/odm/__init__.py          # إصدار الكود المرفوع
git show 62d1a73:MANIFEST.sha256 | head -1    # إن كان 1.3.x فالمانيفست وصل
git log --format="%h %ad %s" --date=short -- .github/workflows
```
إن كان الكود `0.1.3` وسجل `.github/workflows` فيه commit واحد فقط (الأول) فالسبب (A) مؤكَّد.

## 3) الإجراءات النهائية (محقَّقة اليوم 2026-12-14)
| الإجراء | الإصدار | Commit SHA المثبَّت | يطابق الوسم الرسمي الآن؟ | `runs.using` عند الـ SHA |
|---|---|---|---|---|
| `actions/checkout` | v7 | `3d3c42e5aac5ba805825da76410c181273ba90b1` | نعم | node24 |
| `actions/setup-python` | v7 | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` | نعم | node24 |
| `actions/upload-artifact` | v7 (v7.0.2) | `cf430e030ddbb5b0abf93d22962f4752f3646cd9` | نعم | node24 |
| `softprops/action-gh-release` | v3 (v3.0.6) | `76df9a0d4636bcedaa4271df5a97749b18adabf5` | نعم | node24 |

لا إجراءات Docker ولا محلية ولا غير مثبَّتة. `actionlint` نظيف. هذا الإصدار **لا يغيّر ملفَّي الـ workflow** عن 1.3.2 (معرّفا blob مطابقان تمامًا)، ولا كود البرنامج ولا الاختبارات ولا Python.

## 4) كيف تقارن مستودعك بدقة
معرّفات blob في git لملفَّي الـ workflow في كل إصدار (محتوى متطابق = معرّف متطابق). نفّذ في نسختك `git rev-parse 62d1a73:.github/workflows/ci.yml` (والثاني) وقارن:

| الإصدار | `ci.yml` | `build-windows.yml` |
|---|---|---|
| `v0.1.0-phase1` | `06fadc63a710f47afe116037e12874dd063428a8` | `a0c246ceaad14c1871555fc69d29f06dc9243a30` |
| `v0.1.1` | `58a2eedfc99fb5bded5bc47c52fe8930c000db50` | `b5323ad4e5953b8a18d1376b4ffdc84e2cca094d` |
| `v0.1.2` | `70774b1dfe51900de6dea13c522784dd17a03a8e` | `ab4044144e69f9ac473cc1ed9b28a0a547a15f8b` |
| `v0.1.3` | `70774b1dfe51900de6dea13c522784dd17a03a8e` | `ab4044144e69f9ac473cc1ed9b28a0a547a15f8b` |
| `v0.1.3.1` | `74cffa9499c7ed002ba7645614694b84107feae4` | `af0a426b837d33806e2785defb38efb8f2d29c7e` |
| `v0.1.3.2` | `9dce875fe91e59732b905f5465f58e52b7b16b1e` | `83a09d0d3e3cb5acd74c562cb3ad645f1fbee215` |

أو استخدم الأداة المرفقة، وهي تقرأ أي commit في نسختك وتطبع كل `uses:` وحالته:
```
python scripts/check_workflows.py --rev 62d1a73     # مستودعك عند ذلك الـ commit
python scripts/check_workflows.py                    # الملفات على القرص
```
(جرّبتُها على commit الإصدار 1.0 فأظهرت 8 مراجع قديمة، وعلى هذا الأرشيف فأظهرت `OK` للكل.)

## 5) طريقة رفع موثوقة (لا تعتمد على المجلدات المخفية)
1. **الأفضل:** `git` من سطر الأوامر في نسخة مستنسخة: انسخ محتويات الأرشيف فوقها بما فيها `.github`، ثم `git add -A`، `git commit`، `git push`. بعدها نفّذ `python scripts/check_workflows.py --rev origin/main`.
2. **من المتصفح (بدون git) لملفي الـ workflow فقط:** في المستودع اضغط **Add file → Create new file**، اكتب في خانة الاسم `.github/workflows/ci.yml` (الشرطات المائلة تُنشئ المجلدات)، والصق المحتوى الحرفي من القسم 6 (أو من الملف المرفق `ci.yml`)، ثم Commit؛ وكرّر لـ `build-windows.yml`. إن كان الملف موجودًا فافتحه واضغط ✏️ لتحريره بدل إنشائه.
3. بعد أي رفع: افتح الملف على GitHub وتأكد أن أسطر `uses:` تحوي SHA وليس `@v4`، وشغّل **CI** وتأكد أن أول خطوة تطبع `OK` وإصدار `0.1.3`.

## 6) المحتوى الحرفي النهائي
### `.github/workflows/ci.yml`
`````yaml
name: CI
on:
  push:
  pull_request:
  workflow_dispatch:   # lets you start it by hand from the Actions tab
jobs:
  test-linux:
    runs-on: ubuntu-24.04
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0  # v7
        with: { python-version: "3.12", cache: pip, cache-dependency-path: pyproject.toml }
      - name: Verify this checkout matches the release (detects partial or mixed uploads)
        run: python scripts/manifest.py verify
      - run: sudo apt-get update && sudo apt-get install -y aria2 libegl1 libgl1 libxkbcommon0 libdbus-1-3 libfontconfig1
      - run: pip install -e ".[dev]"
      - run: python -m pytest -v -W ignore 2>&1 | tee test-linux.txt; exit ${PIPESTATUS[0]}
        shell: bash
        env: { QT_QPA_PLATFORM: offscreen }
      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9  # v7
        if: always()
        with: { name: test-results-linux, path: test-linux.txt }
  test-windows:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0  # v7
        with: { python-version: "3.12", cache: pip, cache-dependency-path: pyproject.toml }
      - name: Verify this checkout matches the release (detects partial or mixed uploads)
        run: python scripts/manifest.py verify
      - name: Fetch aria2 (checksum verified)
        shell: pwsh
        run: |
          $ver = "1.37.0"; $sha = "67d015301eef0b612191212d564c5bb0a14b5b9c4796b76454276a4d28d9b288"
          Invoke-WebRequest "https://github.com/aria2/aria2/releases/download/release-$ver/aria2-$ver-win-64bit-build1.zip" -OutFile aria2.zip
          if ((Get-FileHash aria2.zip -Algorithm SHA256).Hash.ToLower() -ne $sha) { throw "aria2 checksum mismatch" }
          Expand-Archive aria2.zip -DestinationPath tools
          "ODM_ARIA2=$((Resolve-Path tools\aria2-$ver-win-64bit-build1\aria2c.exe).Path)" | Out-File -Append -Encoding utf8 $env:GITHUB_ENV
      - run: pip install -e ".[dev]"
      - name: Run tests (full log kept as artifact)
        shell: pwsh
        run: |
          python -m pytest -v -W ignore *>&1 | Tee-Object -FilePath test-windows.txt
          exit $LASTEXITCODE
        env: { QT_QPA_PLATFORM: offscreen }
      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9  # v7
        if: always()
        with: { name: test-results-windows, path: test-windows.txt }
`````

### `.github/workflows/build-windows.yml`
`````yaml
name: Build Windows
on:
  workflow_dispatch:
  push:
    tags: ["v*"]
permissions:
  contents: write   # needed only to attach files to a GitHub Release when a v* tag is pushed
jobs:
  build:
    runs-on: windows-latest
    env:
      ARIA2_VERSION: "1.37.0"
      ARIA2_SHA256: "67d015301eef0b612191212d564c5bb0a14b5b9c4796b76454276a4d28d9b288"
      ODM_REQUIRE_ARIA2: "1"
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1  # v7
      - uses: actions/setup-python@6d4fd22b20465ccc0f7354476588e8df7c9ca0e0  # v7
        with: { python-version: "3.12", cache: pip, cache-dependency-path: pyproject.toml }
      - name: Verify this checkout matches the release (detects partial or mixed uploads)
        run: python scripts/manifest.py verify
      - run: pip install -e ".[dev]"

      - name: Fetch aria2 (checksum verified) and its licence files
        shell: pwsh
        run: |
          Invoke-WebRequest "https://github.com/aria2/aria2/releases/download/release-$env:ARIA2_VERSION/aria2-$env:ARIA2_VERSION-win-64bit-build1.zip" -OutFile aria2.zip
          if ((Get-FileHash aria2.zip -Algorithm SHA256).Hash.ToLower() -ne $env:ARIA2_SHA256) { throw "aria2 checksum mismatch" }
          Expand-Archive aria2.zip -DestinationPath tools
          $d = "tools\aria2-$env:ARIA2_VERSION-win-64bit-build1"
          New-Item -ItemType Directory -Force packaging\bin, packaging\licenses\aria2 | Out-Null
          Copy-Item "$d\aria2c.exe" packaging\bin\
          Get-ChildItem $d | Where-Object { $_.Name -match '^(COPYING|LICENSE|AUTHORS|README)' } | Copy-Item -Destination packaging\licenses\aria2\
          @("aria2 $env:ARIA2_VERSION (GPL-2.0-or-later with OpenSSL exception), unmodified official Windows build.",
            "Corresponding source: https://github.com/aria2/aria2/releases/download/release-$env:ARIA2_VERSION/aria2-$env:ARIA2_VERSION.tar.xz",
            "Project page: https://github.com/aria2/aria2") | Out-File packaging\licenses\aria2\SOURCE.txt -Encoding utf8

      - name: Run tests (full log kept as artifact)
        shell: pwsh
        run: |
          $env:ODM_ARIA2 = (Resolve-Path packaging\bin\aria2c.exe).Path
          python -m pytest -v -W ignore *>&1 | Tee-Object -FilePath test-windows.txt
          exit $LASTEXITCODE
        env: { QT_QPA_PLATFORM: offscreen }

      - name: Build with PyInstaller
        run: pyinstaller packaging/odm.spec --noconfirm --distpath dist --workpath build

      - name: Verify bundle contents (self-contained, no Python needed)
        shell: pwsh
        run: |
          $root = "dist\OpenDownloadManager"
          $must = @("OpenDownloadManager.exe","aria2c.exe","qwindows.dll","python312.dll","vcruntime140.dll","msvcp140.dll","LICENSE","SOURCE.txt")
          $missing = @()
          foreach ($n in $must) { if (-not (Get-ChildItem $root -Recurse -Filter $n -ErrorAction SilentlyContinue)) { $missing += $n } }
          Get-ChildItem $root -Recurse -File | Measure-Object Length -Sum | ForEach-Object { "bundle: $($_.Count) files, $([math]::Round($_.Sum/1MB)) MB" }
          if ($missing) { throw "missing from bundle: $($missing -join ', ')" }

      - name: Smoke-test the packaged exe WITHOUT Python on PATH
        shell: pwsh
        run: |
          # strip every directory that contains python / pip / git from PATH, as on a clean user PC
          $clean = ($env:PATH -split ';' | Where-Object { $_ -and -not (Test-Path (Join-Path $_ 'python.exe')) -and -not (Test-Path (Join-Path $_ 'git.exe')) }) -join ';'
          $env:PATH = $clean; Remove-Item Env:PYTHONPATH, Env:PYTHONHOME -ErrorAction SilentlyContinue
          if (Get-Command python -ErrorAction SilentlyContinue) { throw "python is still on PATH; the check would be meaningless" }
          $p = Start-Process dist\OpenDownloadManager\OpenDownloadManager.exe -ArgumentList "--gui-smoke","--out","$PWD\smoke.json" -Wait -PassThru
          Get-Content smoke.json
          if ($p.ExitCode -ne 0) { throw "gui-smoke failed with exit code $($p.ExitCode)" }

      - name: Portable zip
        shell: pwsh
        run: |
          New-Item -ItemType Directory -Force dist-out | Out-Null
          Compress-Archive -Path dist\OpenDownloadManager -DestinationPath dist-out\OpenDownloadManager-Portable.zip
          # prove the zip is usable: unpack elsewhere and run it
          Expand-Archive dist-out\OpenDownloadManager-Portable.zip -DestinationPath "$env:RUNNER_TEMP\portable"
          $p = Start-Process "$env:RUNNER_TEMP\portable\OpenDownloadManager\OpenDownloadManager.exe" -ArgumentList "--selftest","--out","$env:RUNNER_TEMP\portable.json" -Wait -PassThru
          Get-Content "$env:RUNNER_TEMP\portable.json"
          if ($p.ExitCode -ne 0) { throw "portable selftest failed" }

      - name: Installer (Inno Setup)
        shell: pwsh
        run: |
          $iscc = @("C:\Program Files (x86)\Inno Setup 6\ISCC.exe","C:\Program Files\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
          if (-not $iscc) { choco install innosetup -y --no-progress; $iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" }
          $v = (python -c "import odm;print(odm.__version__)")
          & $iscc "/DAppVersion=$v" installer\odm.iss
          if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }
          Copy-Item dist-installer\OpenDownloadManager-Setup.exe dist-out\

      - name: Smoke-test the installer (silent install, run, uninstall)
        shell: pwsh
        run: |
          $dir = "$env:RUNNER_TEMP\odm install"   # a path WITH a space, like "Program Files"
          $i = Start-Process dist-out\OpenDownloadManager-Setup.exe -ArgumentList "/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART","/DIR=`"$dir`"" -Wait -PassThru
          if ($i.ExitCode -ne 0) { throw "installer exit code $($i.ExitCode)" }
          $p = Start-Process "$dir\OpenDownloadManager.exe" -ArgumentList "--selftest","--out","$env:RUNNER_TEMP\st2.json" -Wait -PassThru
          Get-Content "$env:RUNNER_TEMP\st2.json"
          if ($p.ExitCode -ne 0) { throw "installed selftest failed" }
          $u = Start-Process "$dir\unins000.exe" -ArgumentList "/VERYSILENT" -Wait -PassThru
          Start-Sleep 2
          if (Test-Path "$dir\OpenDownloadManager.exe") { throw "uninstall left the program behind" }

      - name: Source archive and checksums
        shell: pwsh
        run: |
          git archive --format=zip --prefix=OpenDownloadManager/ -o dist-out\OpenDownloadManager-Source.zip HEAD
          Copy-Item smoke.png dist-out\window-screenshot.png -ErrorAction SilentlyContinue
          Copy-Item test-windows.txt dist-out\ -ErrorAction SilentlyContinue
          Get-ChildItem dist-out\* -Include *.zip,*.exe | ForEach-Object { "$((Get-FileHash $_ -Algorithm SHA256).Hash.ToLower())  $($_.Name)" } | Out-File dist-out\SHA256SUMS.txt -Encoding ascii

      - uses: actions/upload-artifact@cf430e030ddbb5b0abf93d22962f4752f3646cd9  # v7
        if: always()
        with: { name: odm-windows, path: dist-out/*, if-no-files-found: warn }
      - uses: softprops/action-gh-release@76df9a0d4636bcedaa4271df5a97749b18adabf5  # v3
        if: startsWith(github.ref, 'refs/tags/v')
        with: { files: dist-out/* }
`````

## 7) ما لم يُتحقَّق منه
- لم أصل إلى مستودعك أو إلى commit `62d1a73`، ولم أرفع شيئًا إلى GitHub، ولم أشغّل Actions. لا أدّعي أن التعديلات وصلت أو أن التحذيرات اختفت.
- سبب عدم الوصول مرجَّح (A) وليس مؤكَّدًا.
