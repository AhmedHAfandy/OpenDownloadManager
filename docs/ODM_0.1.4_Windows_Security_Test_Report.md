# ODM 0.1.4 — تقرير اختبارات الأمان على Windows (محدَّث: أربع نقاط بعد مراجعتك)

> **آخر تحديث:** جولة إصلاح دورة حياة aria2 (القسم الأخير من هذا التقرير). إجمالي اختبارات Linux الآن **298** (ناجحة، 0 فاشل، 0 متخطّى). أرقام الأقسام الأقدم (282) تخص الجولة السابقة. Windows لم يُنفَّذ.

**الحالة:** الإصلاح والاختبارات مكتملة على **Linux** (282 من 282). **Windows لم يُنفَّذ**: لا أستطيع تشغيل GitHub Actions ولا أي جهاز Windows، فكل مسار خاص بـ Windows **غير مُتحقَّق منه**. لا أدّعي نجاح Windows، ولم يُشغَّل CI. بانتظار مراجعتك لهذا التقرير قبل أي تشغيل.

## 0) ما أُنجز في هذه الجولة (النقاط الأربع) ويبقى فوقه إصلاح Fail-Closed كاملًا
| # | النقطة | ما فعلتُه |
|---|---|---|
| 1 | SYSTEM إلزامي | `acl_violations` يشترط الآن وجود مدخل **Allow + FullControl لكل من المستخدم الحالي وSYSTEM**؛ أي مدخل Deny مرفوض حتى لو كان للمستخدم أو SYSTEM؛ ما زالت أي SID أخرى والوراثة وأي مدخل موروث مرفوضة |
| 2 | لا PATH لأدوات Windows | `icacls.exe` و`powershell.exe` يُشغَّلان **بمسار مطلق فقط** داخل System32 كما تُبلغ به واجهة النظام `GetSystemDirectoryW` (لا متغيرات البيئة ولا PATH)؛ غياب الأداة ⇒ فشل مغلق؛ حُذف الرجوع إلى الاسم المجرد |
| 3 | اختبار ACL مستقل أصرم | `procnet.evaluate_acl` يطبق السياسة نفسها بشكل **مستقل** (بلا أي استيراد من `odm` ولا استدعاء `acl_violations`، وهذا يُفحص بنيويًا بـ AST) |
| 4 | قراءة `Get-Acl` الصارمة | `_parse_acl` لا يقبل إلا البنية والأنواع المطلوبة بدقة؛ أي غير ذلك ⇒ ACL غير قابلة للتحقق ⇒ لا يُكتب السر |

## 1) الملفات التي تغيّرت
**في هذه الجولة (مقارنة باللقطة السابقة):**
| الملف | التغيير |
|---|---|
| `src/odm/engines/aria2_adapter.py` | `acl_violations` (SYSTEM إلزامي، لا Deny)، `_system_directory`/`_tool_path`، `_run_icacls`/`_run_powershell` بمسار مطلق فقط، `_parse_acl` الصارم + `_read_acl`، `_full_control` أدق (يفصل الأعلام لا بحث نصي فرعي)؛ حُذفت `_system32` |
| `tests/unit/test_engine_conf_hardening.py` | من 38 إلى **86** اختبارًا (انظر القسم 5) |
| `tests/support/procnet.py` | `evaluate_acl` مستقلة وأصرم (SYSTEM إلزامي، لا Deny، لا اسم غير محلول) |
| `tests/unit/test_procnet_parsers.py` | اختبارات مستقلة لكل حالة رفض (33 اختبارًا) |
| هذا التقرير، ملف النتائج، `CHANGELOG.md`، `MANIFEST.sha256` | تحديث |

**تراكميًا مقابل الإصدار 0.1.4:** `aria2_adapter.py`، `base.py` (صنف `EngineSecurityError`)، `test_engine.py` (جسما اختبارين)، `test_engine_security.py` (13 اختبارًا)، `procnet.py`، وملفات الاختبار الجديدة، والتوثيق.

**اختبارات قائمة حُذفت أو استُبدلت بتعليمات منك أو لأن سلوكها تغيّر (بشفافية):**
- حُذف `test_acl_policy_accepts_exactly_the_intended_acl` (كان يقبل المستخدم وحده) واستُبدل بـ `test_acl_policy_accepts_only_the_complete_policy`.
- استُبدل `test_unreadable_or_malformed_acl_output_is_none` بـ `test_unreadable_or_truncated_acl_output_is_none` و`test_wrongly_typed_or_incomplete_acl_output_is_unverifiable` (28 حالة).
- استُبدل `test_acl_output_is_parsed_and_a_collapsed_single_entry_is_normalised`: **التسامح مع كائن ACE مفرد بدل قائمة أُلغي عمدًا** (النقطة 4)، وحلّ محله `test_wellformed_acl_output_is_parsed`.
- أُعيدت كتابة `test_system_tools_are_run_by_absolute_path_not_through_PATH` (لم تعد تعتمد على `SystemRoot`).
- حُذف اختبار تقييم ACL القديم في `test_procnet_parsers.py` (كان لا يشترط SYSTEM) وحلّت محله اختبارات الأداة المستقلة.

## 2) كيف أصبحت السياسة (`acl_violations`)
- **مطلوب:** الوراثة معطّلة؛ المستخدم الحالي **و** SYSTEM، لكلٍّ منهما مدخل **Allow** يتضمن **FullControl** (يُفحص كعلم منفصل في النص `FileSystemRights`، لا بحثًا فرعيًا).
- **ممنوع:** أي SID غير المستخدم الحالي وSYSTEM (Users، Everyone، Authenticated Users، **Administrators**، حسابات أخرى، أسماء غير محلولة)، وأي مدخل **Deny** (حتى للمستخدم أو SYSTEM)، وأي مدخل موروث.
- إن كان المستخدم الحالي هو SYSTEM نفسه يكفي مدخل واحد Allow/FullControl.
- Administrators غير مسموحة عمدًا: يستطيعون أخذ الملكية أصلًا ولا شيء في ODM يحتاجها هنا؛ SYSTEM إلزامية لأن مضادات الفيروسات والنسخ الاحتياطي تعمل بها.

## 3) كيف طُبِّق Fail-Closed (بدون تغيير عن اللقطة السابقة إلا بما سبق)
1. حذف أي ملف قديم (تعذّر الحذف ⇒ فشل). 2. إنشاء ملف جديد فارغ حصريًا (`O_EXCL`). 3. Windows: `icacls` (مسار مطلق) ثم **قراءة الـ ACL الفعلية** وتطبيق السياسة؛ POSIX: فحص `fstat`. 4. **بعد ذلك فقط** يُكتب السر. 5. أي فشل ⇒ إغلاق المقبض، حذف الملف، `EngineSecurityError` (من نوع `EngineUnavailable`) بلا سر، لا إعادة محاولة، ولا يُشغَّل aria2. وكل مسار فشل في `start()`/`_spawn()`/`stop()` ينظّف الملف (الملف التنفيذي المفقود، الخروج الفوري، فشل جاهزية RPC، فشل الكتابة أو التأمين، تكرار المحاولات، `stop()` بعد فشل `start()`).

## 4) كيف يُتحقَّق من الـ ACL الفعلية
بعد `icacls` تُقرأ الـ ACL بـ PowerShell `Get-Acl` (مسار مطلق)، وتُحوَّل كل جهة إلى **SID** (لا تتأثر بلغة النظام)، ثم **تُحلَّل بصرامة** ثم تُطبَّق السياسة:
- `me`: نص SID صالح (`S-1-…`)؛ `protected` و`inherited`: قيم منطقية حقيقية (النص `"false"` لم يعد يتحول إلى `True`)؛ `aces`: قائمة؛ كل مدخل فيه `sid` و`rights` نصان غير فارغين، و`type` بالضبط `Allow` أو `Deny`. أي JSON ناقص أو تالف أو حقل مفقود أو نوع خاطئ ⇒ `None` ⇒ "ACL غير قابلة للتحقق" ⇒ لا يُكتب السر (28 حالة تُختبر).
- **لا يُفترض** أن نجاح `icacls` يعني أمان الـ ACL: تُقرأ وتُتحقق دائمًا.
- أداة اختبار **مستقلة** (`procnet.file_acl_info` + `evaluate_acl`) تقرأ الـ ACL وتطبق السياسة بكودها الخاص، وتُستعمل في اختبارات التكامل الحقيقية على Windows.

## 5) الاختبارات الجديدة ونتائجها
| الموضوع | الاختبارات |
|---|---|
| SYSTEM إلزامي وDeny (النقطة 1) | `test_acl_policy_accepts_only_the_complete_policy`؛ `test_acl_policy_rejects_missing_weak_or_deny_entries` (غياب SYSTEM، SYSTEM بصلاحية Read فقط، SYSTEM Deny، Deny للمستخدم الحالي، المستخدم Deny فقط، Deny لحساب آخر، SYSTEM موروث)؛ `test_acl_policy_when_the_current_user_is_SYSTEM_...`؛ `test_acl_policy_rejects` (11 حالة سابقة) |
| لا PATH (النقطة 2) | `test_system_tools_are_run_by_absolute_path_not_through_PATH`؛ `test_the_system_directory_comes_from_the_OS_not_from_environment_variables`؛ `test_missing_system_tools_mean_failure_and_never_a_PATH_search` (غياب icacls / powershell / كليهما، **مع تنفيذ برنامج مزروع في PATH فعليًا على POSIX** ويثبت أنه لم يُشغَّل)؛ `test_missing_icacls_blocks_the_secret_and_aria2`؛ `test_missing_powershell_blocks_the_secret_and_aria2` (لا سر، لا aria2، لا إعادة محاولة، لا سر في السجلات) |
| اختبار ACL المستقل (النقطة 3) | `test_independent_acl_policy_accepts_the_complete_policy_only`؛ `test_independent_acl_policy_rejects` (19 حالة رفض منفصلة)؛ `test_the_independent_policy_does_not_use_the_programs_own_check` (فحص AST) |
| قراءة `Get-Acl` (النقطة 4) | `test_unreadable_or_truncated_acl_output_is_none` (10)؛ `test_wrongly_typed_or_incomplete_acl_output_is_unverifiable` (28 حالة: حقول مفقودة، `"false"` نصًا، أنواع خاطئة، ACE ناقصة...)؛ `test_wellformed_acl_output_is_parsed`؛ `test_malformed_acl_output_never_reaches_the_secret_write` |
| بقية Fail-Closed (من الجولة السابقة، ما زالت تنجح) | فشل `icacls`، عدم الثقة بنجاحه، فشل كل خطوة مع تتبّع المقابض، الملف القديم، الملف الذي لا يُحذف، دورة حياة المحرك، التكامل الحقيقي (ملف قديم مفتوح، ملف لا يُحذف) |

**الفصل بين المحاكاة والحقيقة:** `test_engine_conf_hardening.py` يحاكي Windows (أدوات وهمية) ويعلن ذلك في رأسه؛ **الحقيقية** هي اختبارات `tests/integration/` التي تعمل على كل نظام وتستعمل `icacls`/`Get-Acl` فعليًا على Windows.

**قبل الإصلاح:** الاختبارات الجديدة على المحوّل السابق (الذي راجعتَه): **33 فشل و86 نجاح**، منها 22 حالة من حالات التحليل (النص `"false"` كان يتحول إلى `True`، وكائن ACE مفرد كان يُقبل)، و3 لاستعمال PATH، و2 لأن SYSTEM كان اختياريًا.
**فحص بالطفرات (12 جديدة، كلها التُقطت):** SYSTEM اختياري (3 اختبارات تفشل)، Deny مقبول (1)، رجوع `icacls` إلى PATH (3)، رجوع `powershell` إلى PATH (3)، مجلد الأدوات من `SystemRoot` (1)، `bool()` لـ protected (6)، ACE مفرد بدل قائمة (1)، `inherited` غير منطقي (3)، `me` غير مفحوص (2)، `FullControl` دائمًا صحيح (2)، وسياسة الاختبار المستقلة بلا SYSTEM (2) أو تتسامح مع Deny (2). (مع 9 طفرات من الجولة السابقة.)

## 6) إجمالي اختبارات Linux (من فك نسخة نظيفة)
**282 اختبارًا: 282 نجحت، 0 فشلت، 0 متخطّاة، 0 تحذيرات من المشروع** (الجزء أ 272، الجزء ب Portable isolation 10). كانت المحصلة السابقة 214. الاختبارات الأمنية الجديدة 13 + 86 + 33. لم يُحذف أي اختبار من الإصدار 0.1.4 (103 دالة ← 150).
**متخطّى غير مبرَّر:** لا يوجد. الحارسان البيئيان الوحيدان: `importorskip` لـ PySide6 في اختبار واحد، و`skip` في `conftest` إن غاب ملف aria2 نفسه (في CI على Windows يُوفَّر دائمًا).

## 7) نتيجة Manifest verify
تغيّرت ملفات مُدرجة في المانيفست (`aria2_adapter.py`، ملفات الاختبار، `CHANGELOG.md`، وهذا التقرير وملف النتائج)، فأعدتُ توليد `MANIFEST.sha256` **بالأداة الأصلية فقط** (`python scripts/manifest.py make`؛ الأداة والصيغة والإصدار 0.1.4 دون تغيير) ثم نفّذتُ `python scripts/manifest.py verify`:

```
ODM installed version in this checkout: 0.1.4  |  manifest files: 95
OK: every file matches the release manifest.
```
وأعدتُ التحقق نفسه من نسخة مفكوكة من الأرشيف المسلَّم (النتيجة في رسالتي المرفقة).

## 8) ما لم أستطع التحقق منه على Windows (كله غير مُنفَّذ)
1. **`GetSystemDirectoryW` عبر `ctypes`** (جديد): يُفترض أنها تعيد `C:\Windows\System32`؛ أي خلل ⇒ تُعدّ الأدوات مفقودة ⇒ المحرك لن يبدأ (فشل مغلق، لا مخاطرة أمنية لكن قد يعطّل المحرك).
2. **سلوك `icacls` الحقيقي:** أن ينتج `/inheritance:r` مع `/grant:r` على ملف جديد ACL مطابقة للسياسة بما فيها مدخل SYSTEM FullControl.
3. **مخرجات `Get-Acl` الفعلية:** أن تكون `protected` و`inherited` قيمًا منطقية JSON حقيقية (`true/false`)، وأن `FileSystemRights` للمدخلين `FullControl`، وأن `type` هو `Allow`/`Deny`. أي اختلاف سيجعل البرنامج **يرفض تشغيل المحرك** بدل أن يقبل ACL غير متحقَّق منها؛ وسيظهر عند أول تشغيل على Windows.
4. **PowerShell:** توفره وزمنه (مرة لكل بدء محرك) وخضوعه لسياسات AppLocker/Constrained Language (المنع ⇒ لا يبدأ المحرك).
5. نتائج `netstat` وCIM في اختبارات التكامل (اختُبرت محلّلاتها فقط بنصوص عيّنة).
6. حسابات غير اعتيادية (خدمة، `USERDOMAIN` لا يطابق المستخدم) قد تُرفض لأن مدخل المستخدم الحالي لن يطابق `me`.
7. **توقّعي (ليس نتيجة):** 282 ناجحًا و0 متخطّى. لم يُشغَّل CI.

## 9) مخاطر وتبعات متبقية
- **Portable على قرص بلا ACL (FAT32/exFAT):** لن يبدأ المحرك (فشل مغلق). **لم أعالجه** بحسب تعليماتك.
- أي برنامج بنفس المستخدم يستطيع قراءة الملف أو الاتصال بمنفذ loopback؛ السر وحده يمنع الأوامر.
- يبقى السر في ملف الإعداد طوال عمل المحرك؛ وبعد انهيار البرنامج كله يبقى حتى أول `stop()`/تشغيل (السر عندها ميّت).
- ما زال فحص المقابس يشترط ألا يفتح المحرك أي UDP؛ إن فتح إصدار Windows مقبسًا فسيفشل الاختبار (متشدد عمدًا).

## 10) تأكيد الحدود
لا تغيير في واجهة البرنامج ولا في التنزيل ولا في إعدادات aria2 غير الأمنية ولا في رقم الإصدار (0.1.4)؛ لم أعالج exFAT/FAT32؛ لم أبدأ التحزيم النهائي؛ لم أنشئ commit أو وسمًا أو إصدارًا؛ لم أرفع شيئًا إلى GitHub (HEAD ما زال commit الإصدار 0.1.4).

## 11) جولة إصلاح دورة حياة aria2 (آخر تحديث)

**المشكلة (أُعيد إنتاجها بعملية حقيقية قبل الإصلاح):** في `_spawn()` إن نجح `Popen` ثم حدث أي استثناء غير `EngineUnavailable` (مثل `RpcError` أو `RuntimeError` أو `KeyError` في معالجة الاستجابة أو خطأ في إنشاء `Aria2Rpc`) كان الاستثناء `except BaseException` يحذف `aria2.conf` ويعيد رفع الاستثناء **دون إيقاف العملية**. فقط مسار مهلة الجاهزية كان يستدعي `_kill()`. والنتيجة: عملية aria2 تبقى تعمل بلا ملف سر ولا مرجع قابل للاستعمال، و`is_alive()` تعيد `True` (فيخرج أي `start()` لاحق مبكرًا كأن المحرك يعمل). وبالفحص وجدتُ جانبين من العيب نفسه: `stop()` كان يصفّر `_proc` حتى لو فشل إيقاف العملية (يضيع المرجع)، وحلقة إعادة المحاولة كانت تكتب عملية جديدة فوق `_proc` فتُفقد أي عملية سابقة بقيت حيّة.

**الإصلاح (`src/odm/engines/aria2_adapter.py` فقط):**
1. في كل مسار فشل بعد نجاح `Popen`: تُوقَف العملية **أولًا** (`_terminate`)، ثم يُصفَّر `_proc` و`_rpc` (فيعيد `is_alive()` القيمة `False`)، ثم يُحذف ملف السر، ثم يُعاد رفع الاستثناء الأصلي دون تغيير (حتى `KeyboardInterrupt`).
2. `_terminate` لا يرفع استثناءً أبدًا (يعمل داخل معالجات أخطاء)، ولا يستدعي `kill()` على عملية انتهت أصلًا، ويستعمل `wait(5)`.
3. إن بقيت العملية حيّة بعد المحاولة يُحفظ مرجعها في `_orphan` ويُسجَّل خطأ بلا سر؛ و`_spawn` يرفض تشغيل محرك ثانٍ فوقها (`EngineUnavailable`)، و`stop()` يعيد محاولة إيقافها.
4. `stop()` لم يعد يضيّع المرجع: بعد المحاولتين اللطيفة والقسرية يحفظ العملية في `_orphan` إن نجت، ويحذف ملف السر في كل الأحوال.
5. **لم يتغير:** سياسة ACL، إنشاء السر، مسارات أدوات Windows، إعادة المحاولة عند `EngineUnavailable` (3 محاولات، مع إيقاف كل عملية)، وعدم إعادة المحاولة عند `EngineSecurityError` وعند الاستثناءات غير المتوقعة (تُعاد كما هي بعد التنظيف).

**الاختبارات الجديدة (16):**
- `tests/unit/test_engine_lifecycle.py` (15): خمسة استثناءات غير متوقعة بعد `Popen` (`RpcError`، `RuntimeError`، `ValueError`، `TypeError`، `KeyboardInterrupt`) تتحقق كل منها من إيقاف العملية وحذف الملف وعدم وجود سر وأن `stop()` (مرتين) آمن؛ استجابة RPC تالفة (`KeyError`)؛ فشل إنشاء `Aria2Rpc`؛ **الترتيب** (العملية تُوقَف قبل حذف الملف)؛ عدم استدعاء `kill()` على عملية منتهية؛ بقاء إعادة المحاولة 3 مرات مع إيقاف كل عملية؛ عدم إعادة محاولة الفشل الأمني ولا وصوله إلى `Popen`؛ إغلاق مقبض `aria2.stdout.log`؛ عملية **لا يمكن قتلها** (يُحفظ مرجعها، ولا يبدأ محرك ثانٍ، ثم `stop()` تنهيها ويمكن البدء من جديد)؛ `stop()` لا ينسى عملية نجت؛ وعملية **نظام تشغيل حقيقية** تُنهى بعد خطأ غير متوقع (تعمل على كل نظام).
- `tests/integration/test_engine_security.py` (1): **aria2 الحقيقي** يُشغَّل ثم يفشل خطوة RPC بخطأ غير متوقع؛ يتحقق أن العملية الحقيقية انتهت وأن الملف محذوف وأن السر لا يظهر في سجل المخرجات وأن `stop()` آمن.

**النتائج الفعلية (Linux، من فك نسخة نظيفة):** **298 اختبارًا نجحت (288 + 10)، 0 فشل، 0 متخطّى، 0 تحذيرات من المشروع.** (كانت 282.) لم يُحذف أي اختبار (162 دالة؛ 103 في 0.1.4، 150 في اللقطة السابقة). **قبل الإصلاح:** الاختبارات الجديدة على المحوّل السابق فشل منها 14 (بعضها لغياب `_orphan`/`_terminate` وبعضها سلوكي، منها اختبار aria2 الحقيقي واختبار العملية الحقيقية). **طفرات:** 8 أجزاء من الإصلاح أُعيد تعطيلها في نسخة مؤقتة فسقطت اختبارات كل مرة (12 و2 و1 و10 و1 و1 و2 و6).

**لم يُختبر على Windows (غير مُنفَّذ):** سلوك `kill()` (= `TerminateProcess`) على `aria2.exe` الحقيقي وعودة `wait()` في وقتها؛ ونجاح حذف `aria2.conf` مباشرة بعد إيقاف العملية (قد يمسكه مضاد فيروسات لحظات)؛ وتشغيل اختباري العملية الحقيقية على Windows Runner. لم يُشغَّل CI.

## ملحق: الفرق الكامل في كود البرنامج مقابل 0.1.4 (`git diff v0.1.4 -- src`)
```diff
diff --git a/src/odm/engines/aria2_adapter.py b/src/odm/engines/aria2_adapter.py
index fa9a6c3..692accf 100644
--- a/src/odm/engines/aria2_adapter.py
+++ b/src/odm/engines/aria2_adapter.py
@@ -8,8 +8,10 @@ Security notes:
 """
 from __future__ import annotations
 
+import json
 import logging
 import os
+import re
 import secrets
 import socket
 import subprocess
@@ -17,7 +19,7 @@ import sys
 import time
 
 from odm.engines.aria2_rpc import Aria2Rpc, RpcError
-from odm.engines.base import DownloadEngine, EngineError, EngineItem, EngineUnavailable
+from odm.engines.base import DownloadEngine, EngineError, EngineItem, EngineSecurityError, EngineUnavailable
 
 log = logging.getLogger("odm.aria2")
 
@@ -25,6 +27,171 @@ _KEYS = ["gid", "status", "totalLength", "completedLength", "downloadSpeed",
          "connections", "errorCode", "errorMessage", "files"]
 
 
+def _is_windows() -> bool:
+    return sys.platform == "win32"
+
+
+SYSTEM_SID = "S-1-5-18"
+_NO_WINDOW = 0x08000000   # CREATE_NO_WINDOW
+
+
+def _secure_error(reason: str) -> EngineSecurityError:
+    """The engine is NOT started. The text never contains the secret (it is built from names and error kinds only)."""
+    return EngineSecurityError(f"The download engine was not started: its secret file could not be created or "
+                               f"secured ({reason}).")
+
+
+def _system_directory() -> str | None:
+    """Windows' System32 directory as reported by the OS (GetSystemDirectoryW), NOT from environment variables or PATH.
+    None off Windows or if the call fails: callers then treat the tool as missing (fail-closed)."""
+    if not _is_windows():
+        return None
+    try:
+        import ctypes
+        buf = ctypes.create_unicode_buffer(1024)
+        n = ctypes.windll.kernel32.GetSystemDirectoryW(buf, len(buf))
+    except (AttributeError, OSError, ImportError):
+        return None
+    return buf.value if 0 < n < len(buf) else None
+
+
+def _tool_path(*parts: str) -> str | None:
+    """Absolute path of a tool inside System32, or None if it is not there. There is NO fallback to a bare name."""
+    base = _system_directory()
+    if not base:
+        return None
+    path = os.path.join(base, *parts)
+    return path if os.path.isfile(path) else None
+
+
+def _creation_flags() -> dict:
+    return {"creationflags": _NO_WINDOW} if _is_windows() else {}
+
+
+def _icacls_args(path: str, user: str, domain: str) -> list[str]:
+    """icacls command that removes inherited permissions and grants only the current user and SYSTEM."""
+    principal = f"{domain}\\{user}" if domain else user
+    return ["icacls", path, "/inheritance:r", "/grant:r", f"{principal}:(F)", f"*{SYSTEM_SID}:(F)"]
+
+
+def _run_icacls(args: list[str]) -> int:
+    """Run icacls ONLY from its absolute System32 path. Missing tool or any failure: -1 (the engine then does not start).
+    args[0] (the bare name 'icacls') is ignored on purpose."""
+    exe = _tool_path("icacls.exe")
+    if exe is None:
+        return -1
+    try:
+        return subprocess.run([exe, *args[1:]], capture_output=True, timeout=30, **_creation_flags()).returncode
+    except (OSError, subprocess.SubprocessError):
+        return -1
+
+
+def _run_powershell(script: str) -> str | None:
+    """Run a PowerShell script ONLY from System32\\WindowsPowerShell\\v1.0 by absolute path. None on ANY failure."""
+    exe = _tool_path("WindowsPowerShell", "v1.0", "powershell.exe")
+    if exe is None:
+        return None
+    try:
+        res = subprocess.run([exe, "-NoProfile", "-NonInteractive", "-Command", script],
+                             capture_output=True, timeout=60, **_creation_flags())
+    except (OSError, subprocess.SubprocessError):
+        return None
+    if res.returncode != 0:
+        return None
+    return res.stdout.decode("utf-8", "replace").strip()
+
+
+_SID_RE = re.compile(r"^S-1-\d+(-\d+)+$")
+
+
+def _parse_acl(info) -> dict | None:
+    """Accept ONLY the exact structure we asked PowerShell for, with the exact types; anything else is None (an ACL that
+    cannot be verified). Booleans must be real JSON booleans: the text "false" is not False."""
+    if not isinstance(info, dict):
+        return None
+    me, protected, aces = info.get("me"), info.get("protected"), info.get("aces")
+    if not (isinstance(me, str) and _SID_RE.match(me)):
+        return None
+    if not isinstance(protected, bool) or not isinstance(aces, list):
+        return None
+    clean = []
+    for ace in aces:
+        if not isinstance(ace, dict):
+            return None
+        sid, kind, rights, inherited = ace.get("sid"), ace.get("type"), ace.get("rights"), ace.get("inherited")
+        if not (isinstance(sid, str) and sid) or kind not in ("Allow", "Deny"):
+            return None
+        if not (isinstance(rights, str) and rights.strip()) or not isinstance(inherited, bool):
+            return None
+        clean.append({"sid": sid, "type": kind, "rights": rights, "inherited": inherited})
+    return {"me": me, "protected": protected, "aces": clean}
+
+
+def _read_acl(path: str) -> dict | None:
+    """The file's REAL access control list as seen by Windows (Get-Acl), with SIDs (locale independent).
+    Returns {"me": SID, "protected": bool, "aces": [{"sid","type","rights","inherited"}]}, or None if the ACL cannot be
+    read or the output is not exactly the expected structure."""
+    quoted = path.replace("'", "''")
+    script = ("$a = Get-Acl -LiteralPath '" + quoted + "'; "
+              "$aces = @($a.Access | ForEach-Object { @{ sid = $(try { $_.IdentityReference.Translate("
+              "[System.Security.Principal.SecurityIdentifier]).Value } catch { $_.IdentityReference.Value }); "
+              "type = [string]$_.AccessControlType; rights = [string]$_.FileSystemRights; inherited = [bool]$_.IsInherited } }); "
+              "ConvertTo-Json -Compress -Depth 5 -InputObject @{ me = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value; "
+              "protected = [bool]$a.AreAccessRulesProtected; aces = $aces }")
+    out = _run_powershell(script)
+    if not out:
+        return None
+    try:
+        return _parse_acl(json.loads(out))
+    except ValueError:
+        return None
+
+
+def _full_control(rights) -> bool:
+    return "FullControl" in {part.strip() for part in str(rights).split(",")}
+
+
+def acl_violations(info: dict) -> list[str]:
+    """Policy for the secret file. REQUIRED: inheritance disabled; the current user AND SYSTEM, each with an Allow entry
+    that has FullControl. FORBIDDEN: any other SID (Users, Everyone, Authenticated Users, Administrators, other accounts,
+    unresolved names), any Deny entry (even for the current user or SYSTEM), any inherited entry.
+    Administrators are deliberately not granted: they can already take ownership of any file and nothing in ODM needs them
+    here. SYSTEM is mandatory (antivirus/backup run as SYSTEM). Returns the violations; empty means acceptable."""
+    problems = []
+    me = info["me"]
+    if info.get("protected") is not True:
+        problems.append("inherited permissions are still active")
+    for ace in info["aces"]:
+        sid = ace["sid"]
+        if ace.get("type") != "Allow":
+            problems.append(f"{ace.get('type')} entry for {sid}")
+        if sid not in (me, SYSTEM_SID):
+            problems.append(f"entry for {sid} ({ace.get('type')})")
+        if ace.get("inherited"):
+            problems.append(f"inherited entry for {sid}")
+    for sid, who in ((me, "the current user"), (SYSTEM_SID, "SYSTEM")):
+        if not any(a["sid"] == sid and a.get("type") == "Allow" and _full_control(a.get("rights")) for a in info["aces"]):
+            problems.append(f"{who} has no Allow/FullControl entry")
+    return problems
+
+
+def _secure_file_windows(path: str) -> None:
+    """Restrict the (still EMPTY) file and verify the result. Raises EngineSecurityError unless the real ACL matches
+    the policy. A zero exit code from icacls is NOT trusted; the ACL is read back and checked."""
+    user = os.environ.get("USERNAME", "")
+    if not user:
+        raise _secure_error("the current Windows user could not be identified")
+    rc = _run_icacls(_icacls_args(path, user, os.environ.get("USERDOMAIN", "")))
+    if rc != 0:
+        raise _secure_error(f"icacls could not restrict the file permissions, exit code {rc}")
+    info = _read_acl(path)
+    if info is None:
+        raise _secure_error("the file permissions could not be read back for verification")
+    problems = acl_violations(info)
+    if problems:
+        raise _secure_error("the file permissions are not private: " + "; ".join(problems))
+
+
 def _free_port() -> int:
     with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
         s.bind(("127.0.0.1", 0))
@@ -41,6 +208,7 @@ class Aria2Adapter(DownloadEngine):
                          retry_wait=retry_wait, max_file_not_found=max_file_not_found,
                          timeout=timeout, connect_timeout=connect_timeout)
         self._proc: subprocess.Popen | None = None
+        self._orphan: subprocess.Popen | None = None   # an engine process that could NOT be stopped: never forgotten
         self._rpc: Aria2Rpc | None = None
         self._port = 0
         self._secret = ""
@@ -68,8 +236,15 @@ class Aria2Adapter(DownloadEngine):
             try:
                 self._spawn()
                 return
+            except EngineSecurityError as exc:     # never retried: retrying cannot make the file safe
+                self._kill()
+                self._remove_conf()
+                log.error("%s", exc)
+                raise
             except EngineUnavailable as exc:
                 last = exc
+        self._kill()
+        self._remove_conf()          # a failed start must not leave the secret on disk
         raise EngineUnavailable(f"could not start aria2: {last}")
 
     def _write_conf(self) -> None:
@@ -94,66 +269,150 @@ class Aria2Adapter(DownloadEngine):
             f"log={os.path.join(self.data_dir, 'aria2.log')}", "log-level=warn",
             "console-log-level=error",
         ]
-        fd = os.open(self._conf, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
-        with os.fdopen(fd, "w", encoding="utf-8") as fh:
-            fh.write("\n".join(lines) + "\n")
+        content = "\n".join(lines) + "\n"
+        # FAIL-CLOSED: the secret goes only into a brand-new, empty file that is verified private BEFORE it is written.
+        self._discard_conf()          # a leftover file may have loose permissions/ACL entries: never reuse it
+        fd = None
+        try:
+            try:                      # O_EXCL: we must be the creator (also refuses to follow a planted link)
+                fd = os.open(self._conf, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
+            except OSError as exc:
+                raise _secure_error(f"the file cannot be created: {type(exc).__name__}") from exc
+            if _is_windows():
+                os.close(fd)          # secure the empty file, then reopen it for writing
+                fd = None
+                _secure_file_windows(self._conf)
+                fd = os.open(self._conf, os.O_WRONLY | os.O_TRUNC)
+            elif os.fstat(fd).st_mode & 0o077:
+                raise _secure_error("the file would be accessible to other users")
+            fh = os.fdopen(fd, "w", encoding="utf-8")
+            fd = None                 # the file object owns the descriptor now
+            with fh:
+                fh.write(content)
+        except BaseException as exc:
+            if fd is not None:
+                try:
+                    os.close(fd)
+                except OSError:
+                    pass
+            self._remove_conf()       # never leave a file that may hold (part of) the secret
+            if isinstance(exc, OSError) and not isinstance(exc, EngineUnavailable):
+                raise _secure_error(f"the file cannot be written: {type(exc).__name__}") from exc
+            raise
+
+    def _discard_conf(self) -> None:
+        """Remove a leftover secret file. If that is impossible the engine must not start."""
+        try:
+            os.remove(self._conf)
+        except FileNotFoundError:
+            return
+        except OSError as exc:
+            raise _secure_error(f"the previous configuration file cannot be removed: {type(exc).__name__}") from exc
 
     def _spawn(self) -> None:
+        self._reap_orphan()           # never start a second engine while an earlier one is still running
         self._secret = secrets.token_urlsafe(24)
         self._port = _free_port()
-        self._write_conf()
-        kwargs = {}
-        if sys.platform == "win32":
-            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
-        out = open(os.path.join(self.data_dir, "aria2.stdout.log"), "ab")
+        spawned: subprocess.Popen | None = None
         try:
-            self._proc = subprocess.Popen([self.binary, f"--conf-path={self._conf}"], stdin=subprocess.DEVNULL,
-                                          stdout=out, stderr=out, **kwargs)
-        except OSError as exc:
-            raise EngineUnavailable(f"cannot execute {self.binary}: {exc}") from exc
-        finally:
-            out.close()
-        self._rpc = Aria2Rpc(self._port, self._secret)
-        deadline = time.monotonic() + 10
-        while time.monotonic() < deadline:
-            if self._proc.poll() is not None:
-                raise EngineUnavailable(f"aria2 exited immediately with code {self._proc.returncode}")
+            self._write_conf()
+            kwargs = {}
+            if sys.platform == "win32":
+                kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
+            out = open(os.path.join(self.data_dir, "aria2.stdout.log"), "ab")
             try:
-                self._version = self._rpc.call("aria2.getVersion")["version"]
-                log.info("aria2 %s listening on 127.0.0.1:%s", self._version, self._port)
-                return
-            except EngineUnavailable:
-                time.sleep(0.1)
-        self._kill()
-        raise EngineUnavailable("aria2 did not become ready within 10 seconds")
+                spawned = subprocess.Popen([self.binary, f"--conf-path={self._conf}"], stdin=subprocess.DEVNULL,
+                                           stdout=out, stderr=out, **kwargs)
+            except OSError as exc:
+                raise EngineUnavailable(f"cannot execute {self.binary}: {exc}") from exc
+            finally:
+                out.close()
+            self._proc = spawned
+            self._rpc = Aria2Rpc(self._port, self._secret)
+            deadline = time.monotonic() + 10
+            while time.monotonic() < deadline:
+                if spawned.poll() is not None:
+                    raise EngineUnavailable(f"aria2 exited immediately with code {spawned.returncode}")
+                try:
+                    self._version = self._rpc.call("aria2.getVersion")["version"]
+                    log.info("aria2 %s listening on 127.0.0.1:%s", self._version, self._port)
+                    return
+                except EngineUnavailable:
+                    time.sleep(0.1)
+            raise EngineUnavailable("aria2 did not become ready within 10 seconds")
+        except BaseException:
+            # WHATEVER failed after the process was started (EngineUnavailable, RpcError, RuntimeError, KeyError,
+            # KeyboardInterrupt ...): first make sure the process is stopped, only then delete the secret file.
+            if spawned is not None:
+                self._terminate(spawned)
+            self._proc = None
+            self._rpc = None
+            self._remove_conf()       # whatever went wrong, the secret must not stay on disk
+            raise
 
-    def _kill(self) -> None:
-        if self._proc and self._proc.poll() is None:
-            self._proc.kill()
+    @staticmethod
+    def _exited(proc) -> bool:
+        try:
+            return proc.poll() is not None
+        except Exception:             # cannot tell: treat as still running (the safe assumption here)
+            return False
+
+    def _terminate(self, proc) -> bool:
+        """Best effort, never raises (it runs inside error handlers): make sure `proc` is dead.
+        True if it is. If it survives, the reference is KEPT in self._orphan so it is never lost and can be retried
+        by stop() / the next start(). kill() is not called on a process that already exited."""
+        if proc is None:
+            return True
+        if not self._exited(proc):
             try:
-                self._proc.wait(5)
-            except subprocess.TimeoutExpired:
+                proc.kill()
+            except Exception:         # already gone, permission denied ...
                 pass
-
-    def stop(self) -> None:
-        if self._proc is None:
-            return
-        if self.is_alive():
             try:
-                self._rpc.call("aria2.shutdown")  # graceful: flushes .aria2 control files
-                self._proc.wait(10)
-            except Exception:
-                self._proc.terminate()
-                try:
-                    self._proc.wait(5)
-                except subprocess.TimeoutExpired:
-                    self._kill()
-        self._proc = None
+                proc.wait(5)
+            except Exception:         # timeout or any other problem
+                pass
+        if self._exited(proc):
+            if self._orphan is proc:
+                self._orphan = None
+            return True
+        self._orphan = proc
+        log.error("an aria2 process (pid %s) could not be stopped", getattr(proc, "pid", "?"))   # never the secret
+        return False
+
+    def _reap_orphan(self) -> None:
+        if self._orphan is not None and not self._terminate(self._orphan):
+            raise EngineUnavailable("a previous aria2 process could not be stopped; not starting another one")
+
+    def _kill(self) -> None:
+        self._terminate(self._proc)
+
+    def _remove_conf(self) -> None:
         try:
             os.remove(self._conf)  # contains the RPC secret
         except OSError:
             pass
 
+    def stop(self) -> None:
+        proc = self._proc
+        try:
+            if proc is not None and not self._exited(proc):
+                try:
+                    self._rpc.call("aria2.shutdown")  # graceful: flushes .aria2 control files
+                    proc.wait(10)
+                except Exception:
+                    try:
+                        proc.terminate()
+                        proc.wait(5)
+                    except Exception:
+                        pass
+                self._terminate(proc)         # forceful if still alive; keeps the reference if it cannot be stopped
+            if self._orphan is not None:
+                self._terminate(self._orphan)  # an earlier failed start may have left one behind
+        finally:
+            self._proc = None
+            self._remove_conf()
+
     # -- operations ----------------------------------------------------------
     def _call(self, method: str, *params):
         if not self.is_alive() or self._rpc is None:
diff --git a/src/odm/engines/base.py b/src/odm/engines/base.py
index 4e1a4a3..2f8b4e9 100644
--- a/src/odm/engines/base.py
+++ b/src/odm/engines/base.py
@@ -13,6 +13,11 @@ class EngineUnavailable(EngineError):
     """The engine process is not running / not reachable."""
 
 
+class EngineSecurityError(EngineUnavailable):
+    """The engine was NOT started because its secret file could not be created or secured (fail-closed).
+    Never retried. The message never contains the secret."""
+
+
 @dataclass
 class EngineItem:
     gid: str
```
