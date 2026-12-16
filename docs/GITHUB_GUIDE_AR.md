# دليل GitHub خطوة بخطوة (بناء Windows لـ ODM)

> ما يحتاجه الأمر: حساب GitHub مجاني، ومتصفح. لا تحتاج تثبيت أي أدوات برمجية إذا استخدمت رفع الملفات من المتصفح.

## 1) إنشاء المستودع
1. ادخل github.com وسجّل الدخول، ثم **+** (أعلى اليمين) ← **New repository**.
2. **Repository name:** `OpenDownloadManager`. اختر **Public** (البناء على Windows مجاني للمستودعات العامة).
3. **لا** تضف README أو .gitignore أو License (موجودة في المشروع). اضغط **Create repository**.

## 2) رفع الملفات
**الطريقة أ — من المتصفح (بدون Git):**
1. فك ضغط `OpenDownloadManager-Phase1.1.zip` على جهازك؛ سيظهر مجلد `OpenDownloadManager`.
2. في صفحة المستودع الفارغة اضغط **uploading an existing file**.
3. افتح مجلد `OpenDownloadManager` واسحب **محتوياته** (لا المجلد نفسه) إلى الصفحة، **بما فيها مجلد `.github`**. تنبيه: المجلدات المخفية قد لا تظهر؛ في Windows فعّل View ← Show ← Hidden items. إن لم يُرفع `.github` فلن تظهر Actions.
4. اكتب رسالة مثل `Phase 1.1` واضغط **Commit changes**.

**الطريقة ب — بأوامر Git (إن كان Git مثبتًا عندك):**
```
cd OpenDownloadManager
git remote add origin https://github.com/<اسم-حسابك>/OpenDownloadManager.git
git branch -M main
git push -u origin main
```
(الأرشيف يحتوي مجلد `.git` بسجل الالتزامات.)

تحقق: يجب أن ترى في المستودع المجلدات `src` و`tests` و`.github/workflows` والملفين `ci.yml` و`build-windows.yml`.

## 3) تشغيل CI (الاختبارات)
1. تبويب **Actions**. إن ظهرت رسالة تطلب التفعيل اضغط **I understand my workflows, go ahead and enable them**.
2. اختر **CI** من القائمة اليسرى ← **Run workflow** ← **Run workflow**. (يعمل أيضًا تلقائيًا مع كل رفع.)
3. انتظر نحو 5–10 دقائق. علامة ✅ خضراء = نجح، ❌ = فشل. افتح المهمة `test-windows` لقراءة السجل.
4. في أسفل صفحة التشغيل قسم **Artifacts**: `test-results-windows` و`test-results-linux` (سجل كل الاختبارات).
**أرسل لي نتيجة `test-windows` (حتى لو فشلت) قبل أي بناء.**

## 4) تشغيل Build Windows
1. **Actions** ← **Build Windows** ← **Run workflow** ← فرع `main` ← **Run workflow**.
2. المدة التقريبية 10–20 دقيقة. الخطوات بالترتيب: تنزيل aria2 والتحقق من بصمته، الاختبارات، PyInstaller، فحص محتويات الحزمة، تشغيلها **بدون Python**، Portable، المثبّت، تثبيته وتشغيله وإزالته.
3. أي خطوة حمراء تتوقف عندها العملية؛ افتحها وانسخ آخر 40 سطرًا من السجل وأرسلها لي.

## 5) تنزيل Artifacts
1. افتح التشغيل المكتمل من تبويب **Actions**.
2. انزل إلى **Artifacts** واضغط الاسم `odm-windows` (ملف ZIP يحوي: `OpenDownloadManager-Setup.exe`، `OpenDownloadManager-Portable.zip`، `OpenDownloadManager-Source.zip`، `SHA256SUMS.txt`، `window-screenshot.png`، سجل الاختبارات).
3. الـ Artifacts تُحذف تلقائيًا بعد 90 يومًا. تحتاج تسجيل الدخول لتنزيلها.
4. تحقق من سلامة الملف بعد التنزيل (PowerShell): `Get-FileHash .\OpenDownloadManager-Setup.exe -Algorithm SHA256` وقارن بـ `SHA256SUMS.txt`.

## 6) إنشاء GitHub Release (نسخة عامة)
لا تفعل هذا قبل أن ينجح Build ويُختبر المثبّت يدويًا (انظر `WINDOWS_REVIEW_REPORT.md`).
**الأسهل (تلقائي):** يُنشئ الـ workflow الـ Release بنفسه عند دفع وسم `v*`:
- من المتصفح: **Releases** ← **Draft a new release** ← **Choose a tag** اكتب `v0.1.1` ← **Create new tag** ← **Create release** (يطلق البناء ويرفق الملفات).
- أو بأوامر Git: `git tag v0.1.1` ثم `git push origin v0.1.1`.
بعد انتهاء Build افتح **Releases**: ستجد الملفات مرفقة. حرّر وصف الإصدار واكتب ما فيه من تغييرات (من `CHANGELOG.md`)، وأضف التنبيه: *"غير موقَّع رقميًا، قد يعرض Windows تحذير SmartScreen"*.

## استكشاف الأخطاء الشائعة
- **لا تظهر Actions أو workflow:** مجلد `.github` لم يُرفع، أو الفرع ليس `main`.
- **Build ينتهي بـ aria2 checksum mismatch:** غيّر الإصدار/البصمة؛ لا تتجاوز هذا الفحص.
- **missing from bundle:** أرسل لي السجل لأعدّل ملف PyInstaller.
- **SmartScreen عند التشغيل:** طبيعي لبرنامج غير موقَّع؛ More info ← Run anyway.

---
## تنبيه مهم: مجلد `.github` المخفي قد لا يُرفع (أُضيف في 1.3.3)
في الجولات السابقة بقيت ملفات workflow القديمة في المستودع بينما حُدِّث باقي الكود. ملفات `.github/workflows` هي التي تحدد ما يُشغَّل على GitHub؛ إن لم تُستبدل فستظل التحذيرات والنسخ القديمة تظهر مهما حدّثنا الأرشيف.
- بعد كل رفع نفّذ في نسخة مستنسخة: `python scripts/check_workflows.py --rev origin/main` (أو بدون `--rev` للملفات المحلية). يجب أن تكون النتيجة `RESULT: every action is the expected SHA-pinned version.`
- إن لم يكن عندك git: أنشئ/حرّر الملفين من واجهة GitHub (Add file → Create new file، الاسم `.github/workflows/ci.yml`) والصق المحتوى من الملفين المرفقين.
- افتح الملف على GitHub وتأكد بعينك أن أسطر `uses:` تحوي SHA طويلًا لا `@v4`.

---
## نسخة Portable والنسخة المثبتة (أُضيف في 0.1.4)
- ملف `OpenDownloadManager-Portable.zip` يحوي `odm-portable.json` ويخزّن بياناته في `Data\` بجوار البرنامج؛ و`OpenDownloadManager-Setup.exe` يحوي `odm-installed.json` ويستعمل `%LOCALAPPDATA%\OpenDownloadManager`. لا تحذف هذين الملفين.
- Build Windows يشغّل الآن `scripts/exe_isolation_check.py` على الملفات التنفيذية الحقيقية (من الـ ZIP ومن المثبّت)، ويرفع التقرير `exe-isolation-windows.json` ضمن Artifacts. أرسل لي هذا الملف (أو سجل الخطوة) لأتحقق من نتائج Windows الفعلية.
