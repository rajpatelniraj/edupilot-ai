# EduPilot AI

कोचिंग संस्थानों के लिए वेब ऐप। एक ही इंस्टॉलेशन में अलग-अलग संस्थान अपने बैच, प्रवेश, हाज़िरी, फीस, नोट्स और अभ्यास प्रश्न संभाल सकते हैं। इंटरफ़ेस अंग्रेज़ी में है। AI Studio में हिन्दी और अंग्रेज़ी का विकल्प है।

**Windows 11 पर शुरुआत** — Python 3.12 x64 और Python Launcher (py) इंस्टॉल करें। पूरे प्रोजेक्ट की कॉपी लें और मुख्य फ़ोल्डर में `Setup.bat` डबल-क्लिक करें। पहली बार पैकेज डाउनलोड करने के लिए इंटरनेट चाहिए। पहले से कोई विद्यार्थी, नकली भुगतान या डिफ़ॉल्ट पासवर्ड नहीं है।

[इंस्टॉलेशन](#install) · [पुराना डेटा](#upgrade) · [पहला बैच](#first) · [फ़ोल्डर](#structure) · [बैकअप](#backup) · [समस्याएँ](#help)

<a id="install"></a>
## 1. Windows पर इंस्टॉल करें

1. [Python for Windows](https://www.python.org/downloads/windows/) से Python 3.12 का 64-bit इंस्टॉलर लें। इंस्टॉलेशन में Python Launcher और Add Python to PATH चुनें। PowerShell में `py -3.12 --version` चलाकर जाँचें।
2. GitHub में **Code → Download ZIP** चुनें और पूरा प्रोजेक्ट Extract All से निकालें। Git इस्तेमाल करते हैं तो नीचे वाला विकल्प भी है। Private repository के लिए अपने अधिकृत GitHub account से sign in करें।
3. वह फ़ोल्डर खोलें जिसमें `Setup.bat`, `frontend` और `backend` एक साथ दिखें। ZIP के अंदर से ऐप न चलाएँ। VS Code में इसी फ़ोल्डर को खोलें।
4. पुराने संस्करण का डेटा चाहिए तो **पहले चरण 2 पढ़ें**। नई शुरुआत के लिए `Setup.bat` खोलें।
5. Setup ज़रूरत पर अलग Python environment बनाता है, dependencies इंस्टॉल करता है, database migrations और Django checks चलाता है और server शुरू करता है।
6. पहली बार [Create your institute](http://127.0.0.1:8000/join/) खुलेगा। उसके बाद [Sign in](http://127.0.0.1:8000/login/) खुलेगा। अगर browser न खुले तो terminal में server शुरू होने के बाद लिंक स्वयं खोलें।
7. काम करते समय terminal खुला रखें। बंद करने के लिए **Ctrl+C** दबाएँ। अगली बार भी वही `Setup.bat` चलाएँ। अलग frontend server या npm की ज़रूरत नहीं है।

Git से लेने और शुरू करने का वैकल्पिक तरीका

```powershell
git clone https://github.com/rajpatelniraj/edupilot-ai.git
cd edupilot-ai
.\Setup.bat
```

<a id="upgrade"></a>
## 2. v2 से अपना डेटा लाएँ

1. पुराना server बंद करें। पुरानी फ़ाइलें सुरक्षित रखें और नए संस्करण को अलग फ़ोल्डर में रखें।
2. पुराने regular workspace की `db.sqlite3` फ़ाइल की बैकअप कॉपी बनाएँ। इसे नए प्रोजेक्ट के `backend/db.sqlite3` स्थान पर **पहली बार चलाने से पहले** कॉपी करें। पुराना demo database या virtual environment कॉपी न करें।
3. अगर नए स्थान पर database पहले से है तो उसे overwrite न करें। अलग खाली फ़ोल्डर में recovery जाँचें। दो databases का अपने आप विलय नहीं होता।
4. Setup चलाएँ। पुराने login से प्रवेश करें और विद्यार्थियों की संख्या, बकाया और दो-तीन पुरानी रसीदें मिलाएँ।

<a id="first"></a>
## 3. पहला संस्थान चलाएँ

| क्रम | स्क्रीन | क्या करें |
|---|---|---|
| 1 | Register your institute | अपना username, सुरक्षित password और संस्थान का नाम भरें। पहला खाता Owner है। |
| 2 | Accounts | शिक्षक का login बनाएँ। Teacher के लिए Linked student खाली छोड़ें। |
| 3 | Batches | बैच का नाम, समय और शिक्षक चुनें। Owner बिना शिक्षक के भी बैच बना सकता है। |
| 4 | Students | बैच, नाम, दस अंकों का भारतीय मोबाइल नंबर और पूरे कोर्स की फीस रुपये में भरें। |
| 5 | Accounts | Student और Parent के लिए अलग login बनाएँ। दोनों में सही विद्यार्थी लिंक करें। |
| 6 | Attendance | बैच और तारीख चुनें, Load दबाएँ, सभी को Present या Absent चिह्नित करके Save करें। सुधार के लिए उसी दिन को फिर लोड करें। |
| 7 | Fees | भुगतान मिलने के बाद Record payment में रकम और माध्यम दर्ज करें। रसीद Print या Save PDF करें। Export CSV से भुगतान सूची लें। |
| 8 | Classroom | बैच के लिए शीर्षक और टेक्स्ट नोट्स प्रकाशित करें। |
| 9 | Practice | विषय, प्रश्न, चार विकल्प और सही उत्तर भरें। छात्र एक बार उत्तर देता है। Topic accuracy में परिणाम देखें। |
| 10 | AI Studio | अपने नोट्स से अभ्यास या सात दिन की योजना बनाएँ। प्रकाशित करने से पहले सामग्री जाँचें। |

**फीस जाँचने का उदाहरण** — ₹15,000 की कोर्स फीस में ₹5,000 प्राप्त होने पर ₹10,000 बकाया दिखेगा। Cash, Bank या UPI की मैनुअल एंट्री अपने आप पैसे नहीं काटती। खुला ऑनलाइन checkout होने पर उसी विद्यार्थी की मैनुअल एंट्री रुकती है।

## 4. किसे क्या दिखाई देता है

| भूमिका | पहुँच |
|---|---|
| Owner | अपने संस्थान के विद्यार्थी, शिक्षक, बैच, फीस, सदस्यता, रिमाइंडर और रिपोर्ट |
| Teacher | अपने निर्धारित बैच, उनकी हाज़िरी, नोट्स, प्रश्न और AI Studio |
| Student | खुद की हाज़िरी, फीस, रसीद, बैच नोट्स और MCQ प्रयास |
| Parent | लिंक किए बच्चे की हाज़िरी, फीस, नोट्स और परिणाम |
| Platform administrator | Django admin में संस्थान की स्थिति और सिस्टम खाते। यह संस्थान के Owner से अलग है। |

हर login का username पूरे installation में अलग होना चाहिए। पासवर्ड बदलने के लिए sidebar में Password खोलें। Platform administrator बनाने के लिए setup के बाद मुख्य फ़ोल्डर में `.\.venv\Scripts\python.exe backend\manage.py createsuperuser` चलाएँ और [Admin](http://127.0.0.1:8000/admin/) खोलें।

<a id="structure"></a>
## 5. Project structure और request flow

| स्थान | ज़िम्मेदारी |
|---|---|
| `Setup.bat` | Windows पर इंस्टॉलेशन और हर बार ऐप शुरू करना |
| `frontend/templates/` | Login, dashboard, billing, receipt और service worker की Django templates |
| `frontend/assets/` | CSS, JavaScript, dark mode, icon और PWA manifest |
| `backend/launch.py` | स्थानीय server और browser खोलना |
| `backend/campus/` | Settings, URL routing, ASGI और WSGI |
| `backend/core/models.py` | संस्थान, खाते, बैच, विद्यार्थी, भुगतान और अन्य database models |
| `backend/core/views.py` | Login, permissions, forms, dashboard और AI requests |
| `backend/core/gateway.py` | Razorpay checkout, subscription, webhook verification और balance |
| `backend/core/operations.py` | Billing actions, consent, reminders और local study tools |
| `backend/core/migrations/` | Database schema का version history |
| `backend/core/tests.py`, `backend/core/test_billing.py` | Automated regression tests |
| `backend/backup.py` | SQLite database की जाँची हुई कॉपी बनाना |
| `backend/requirements.txt` | Python packages और versions |

Browser से request Django URL router तक जाती है। संबंधित view login, भूमिका और संस्थान की जाँच करता है, फिर ORM से डेटा पढ़ता या बदलता है। Django frontend template में परिणाम भरकर HTML भेजता है। इसलिए frontend की HTML फ़ाइल सीधे खोलने से login और database नहीं चलेंगे।

## 6. वैकल्पिक सेवाएँ

Local setup बिना API keys के चलेगा। `backend/.env.example` में variable names हैं। सामान्य Windows launcher .env फ़ाइल अपने आप नहीं पढ़ता। ज़रूरत पर server process में environment variables सेट करें। API keys, passwords, database और backups GitHub पर अपलोड न करें।

- **Study tools** — बिना key के महत्वपूर्ण वाक्यों का चयन, खाली जगह वाले MCQ और सात दिन की योजना बनती है। विस्तृत AI उत्तरों के लिए OPENAI_API_KEY और वैकल्पिक AI_MODEL चाहिए। छात्र की व्यक्तिगत जानकारी prompt में न डालें।
- **Billing** — Trial में 30 विद्यार्थी। प्रस्तावित मासिक tiers Basic ₹499 / 100, Professional ₹1,499 / 500 और Premium ₹2,999 / 1,500 हैं। नए admission पर सीमा जाँची जाती है। सदस्यता समाप्त होने पर पुराना डेटा उपलब्ध रहता है।
- **Razorpay** — Platform subscription के लिए RZP_PLATFORM_KEY, SECRET और WEBHOOK के पूर्ण नाम उदाहरण फ़ाइल में हैं। संबंधित तीन monthly plan IDs सेट करें। कोर्स फीस के लिए संस्थान की अलग merchant credentials लगती हैं। RZP_1_KEY आदि में 1 की जगह Billing पेज का institute ID दें। सार्वजनिक HTTPS staging पर /hooks/razorpay/PLATFORM/ और /hooks/razorpay/1/ जैसे endpoints इस्तेमाल करें। Windows setup live payments बंद रखता है। Review स्थिति में पहले provider ledger से मिलान करें।
- **SMS और WhatsApp** — Twilio credentials, sender और स्वीकृत template की ज़रूरत है। Billing → Fee reminders में अनुमति दर्ज करने के बाद ही सही recipient को संदेश भेजें। प्रति छात्र प्रति चैनल 24 घंटे में एक reminder की सीमा है। Accepted का अर्थ provider ने request स्वीकार की है। डिलीवरी की अलग जाँच करें।

<a id="backup"></a>
## 7. बैकअप और maintenance

मुख्य फ़ोल्डर से PowerShell में चलाएँ। बैकअप के लिए पहली command पर्याप्त है।

```powershell
.\.venv\Scripts\python.exe backend\backup.py
.\.venv\Scripts\python.exe backend\manage.py check
.\.venv\Scripts\python.exe backend\manage.py makemigrations --check
.\.venv\Scripts\python.exe backend\manage.py test core
```

बैकअप `backend/backups/` में रहेगा। इसकी अलग सुरक्षित कॉपी रखें। Restore जाँचने के लिए नए खाली installation में बैकअप को `backend/db.sqlite3` नाम से रखें और चरण 2 दोहराएँ। PostgreSQL के लिए अलग database backup और restore प्रक्रिया चाहिए।

## 8. Developer setup और deployment

Linux या macOS पर repository root से

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements.txt
cd backend
python manage.py migrate
python manage.py test core
python launch.py
```

Local server केवल इसी कंप्यूटर के 127.0.0.1 पर चलता है। फोन पर localhost खोलने से PC का server नहीं खुलेगा। ऐप चलाने के लिए server से कनेक्शन ज़रूरी है।

Docker staging के लिए backend/.env.example की निजी कॉपी backend/.env में रखें। अलग random SECRET_KEY और DB_PASSWORD सेट करें, दोनों के लिए अलग-अलग 48-byte hex मान बनाएँ। HOSTS में अपना सही domain दें। HTTPS reverse proxy को Host header सुरक्षित रखना चाहिए और X-Forwarded-Proto खुद सेट करना चाहिए। Public signup डिफ़ॉल्ट रूप से बंद है।

```bash
docker compose --env-file backend/.env build
docker compose --env-file backend/.env run --rm web python manage.py migrate
docker compose --env-file backend/.env run --rm web python manage.py check --deploy
docker compose --env-file backend/.env up -d
```

<a id="help"></a>
## 9. सामान्य समस्याएँ

| समस्या | समाधान |
|---|---|
| py command नहीं मिलती | Python 3.12 x64 का Launcher इंस्टॉल करें और terminal फिर खोलें। |
| Package install रुका | इंटरनेट और Python version जाँचें। Setup फिर चलाएँ। |
| Port 8000 already in use | पहले से खुला EduPilot terminal देखें। पुराने server को Ctrl+C से बंद करें। |
| Template या CSS नहीं मिली | पूरा प्रोजेक्ट निकालें। frontend और backend को एक ही parent folder में रखें। |
| पुराना डेटा नहीं दिख रहा | server रोककर चरण 2 में बताई database location जाँचें। |
| Payment या SMS बंद है | संबंधित provider configuration देखें। सामान्य admission और फीस रिकॉर्डिंग बिना keys चलती हैं। |

## 10. Verification

SQLite और PostgreSQL 16 पर 23 automated tests पास हुए। स्थानीय Chromium में registration से receipt बनाने तक की जाँच हुई। इस release में sample workspace और simulated checkout हटाए गए हैं। बाहरी सेवाओं के tests mock responses इस्तेमाल करते हैं। असली Windows मशीन, Docker staging, live provider accounts और production security review अभी सत्यापित नहीं हुए हैं। पहले काल्पनिक डेटा से अपना workflow जाँचें।
