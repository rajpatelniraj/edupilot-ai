(() => {
  const header = document.getElementById("lp-top");
  const onScroll = () => {
    header?.classList.toggle("is-scrolled", window.scrollY > 12);
  };
  onScroll();
  window.addEventListener("scroll", onScroll, { passive: true });

  const menuBtn = document.getElementById("lp-menu-btn");
  const drawer = document.getElementById("lp-drawer");
  if (menuBtn && drawer) {
    const closeDrawer = () => {
      drawer.hidden = true;
      menuBtn.setAttribute("aria-expanded", "false");
    };
    menuBtn.addEventListener("click", () => {
      const open = drawer.hidden;
      drawer.hidden = !open;
      menuBtn.setAttribute("aria-expanded", String(open));
    });
    drawer.querySelectorAll("a").forEach((link) => {
      link.addEventListener("click", closeDrawer);
    });
  }

  const bindTabGroup = (tabSelector, panelSelector, dataAttr, idPrefix) => {
    const tabs = Array.from(document.querySelectorAll(tabSelector));
    const panels = Array.from(document.querySelectorAll(panelSelector));
    if (!tabs.length) return;
    const select = (key) => {
      for (const tab of tabs) {
        const active = tab.dataset[dataAttr] === key;
        tab.classList.toggle("is-active", active);
        tab.setAttribute("aria-selected", String(active));
      }
      for (const panel of panels) {
        const active = panel.id === `${idPrefix}${key}`;
        panel.hidden = !active;
        panel.classList.toggle("is-active", active);
      }
    };
    tabs.forEach((tab, idx) => {
      tab.addEventListener("click", () => select(tab.dataset[dataAttr]));
      tab.addEventListener("keydown", (e) => {
        if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
        e.preventDefault();
        const next = (idx + (e.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length;
        tabs[next].focus();
        select(tabs[next].dataset[dataAttr]);
      });
    });
  };

  bindTabGroup(".lp-role-tab", ".lp-role-panel", "role", "panel-");
  bindTabGroup(".lp-tour-tab", ".lp-tour-panel", "tour", "tour-");

  const HI = {
    nav_features: "फ़ीचर्स",
    nav_tour: "डेमो टूर",
    nav_how: "कैसे काम करता है",
    nav_roles: "भूमिकाएँ",
    nav_pricing: "प्लान",
    nav_faq: "सवाल",
    nav_signin: "साइन इन",
    nav_trial: "फ्री ट्रायल शुरू करें",
    nav_trial_arrow: "फ्री ट्रायल शुरू करें →",
    nav_open: "वर्कस्पेस खोलें",
    nav_register: "संस्थान जोड़ें",
    hero_eyebrow: "भारतीय कोचिंग संस्थानों के लिए बनाया गया",
    hero_h1_pre: "बैच, फीस, हाज़िरी और",
    hero_h1_accent: "AI पढ़ाई की तैयारी",
    hero_h1_post: "एक ही जगह संभालें।",
    hero_lead:
      "EduPilot AI अलग-अलग रजिस्टर, स्प्रेडशीट और फीस डायरी की जगह एक शांत पोर्टल देता है जो Owner, शिक्षक, छात्र और अभिभावक सबको जोड़ता है — प्रिंट होने वाली रसीद और English / हिन्दी स्टडी टूल्स के साथ।",
    hero_cta_primary: "अपना संस्थान बनाएँ →",
    hero_cta_signin: "वर्कस्पेस में साइन इन करें →",
    hero_cta_secondary: "प्रोडक्ट टूर देखें",
    trust_1: "✓ 30 छात्रों का फ्री ट्रायल",
    trust_2: "✓ कोई जटिल सेटअप नहीं",
    trust_3: "✓ English और हिन्दी AI Studio",
    trust_4: "✓ मोबाइल PWA रेडी",
    float_top_t: "रसीद तैयार",
    float_top_s: "Cash, UPI, Bank या Razorpay",
    float_bot_t: "ऑफलाइन भी काम करे",
    float_bot_s: "सारांश, MCQ और 7-दिन की योजना",
    strip_1_t: "मल्टी-टेनेंट सुरक्षा",
    strip_1_s: "हर संस्थान का डेटा पूरी तरह अलग",
    strip_2_t: "4 भूमिकाएँ",
    strip_2_s: "Owner, शिक्षक, छात्र और अभिभावक",
    strip_3_t: "हिन्दी और English",
    strip_3_s: "द्विभाषी AI Studio और स्टडी प्लान",
    strip_4_t: "UPI / Razorpay रेडी",
    strip_4_s: "प्रिंट रसीद और CSV लेजर",
    how_kicker: "कैसे काम करता है",
    how_h2: "मिनटों में शुरू करें — किसी टेक टीम की ज़रूरत नहीं",
    how_p:
      "अपना कोचिंग संस्थान रजिस्टर करें, बैच बनाएँ और शिक्षकों, छात्रों व अभिभावकों को एक आसान वर्कफ़्लो में जोड़ें।",
    step_1_t: "संस्थान रजिस्टर करें",
    step_1_p: "Owner के रूप में साइन अप करें और 30 छात्रों के फ्री ट्रायल के साथ निजी वर्कस्पेस शुरू करें।",
    step_2_t: "बैच और खाते जोड़ें",
    step_2_p: "समय तय करें, शिक्षक जोड़ें, मोबाइल नंबर जाँच के साथ एडमिशन लें और अभिभावक/छात्र लॉगिन लिंक करें।",
    step_3_t: "दैनिक कक्षा और फीस संभालें",
    step_3_p: "हाज़िरी लगाएँ, Cash/UPI/Bank या Razorpay भुगतान दर्ज करें, PDF रसीद प्रिंट करें और नोट्स व MCQ दें।",
    step_4_t: "AI से तैयारी तेज़ करें",
    step_4_p: "नोट्स से मुख्य बिंदु, खाली जगह वाले MCQ और 7-दिन की अध्ययन योजना English या हिन्दी में बनाएँ।",
    tour_kicker: "इंटरैक्टिव प्रोडक्ट टूर",
    tour_h2: "EduPilot AI की असली स्क्रीन देखें",
    tour_p: "नीचे टैब बदलकर काल्पनिक टेस्ट डेटाबेस से ली गई असली ऐप स्क्रीन देखें।",
    tour_tab_overview: "डैशबोर्ड",
    tour_tab_attendance: "हाज़िरी",
    tour_tab_receipt: "फीस रसीद",
    tour_tab_result: "MCQ और परिणाम",
    tour_tab_mcq: "AI स्टडी टूल्स",
    tour_1_t: "Owner ओवरव्यू डैशबोर्ड",
    tour_1_p: "कुल छात्र, आज की हाज़िरी, जमा फीस, बकाया रकम, 7 दिनों का ट्रेंड और हाल के एडमिशन एक ही स्क्रीन पर।",
    tour_2_t: "तेज़ दैनिक हाज़िरी (मोबाइल फ्रेंडली)",
    tour_2_p: "कोई भी बैच और तारीख चुनकर हर छात्र को Present या Absent चिह्नित करें और सेकंडों में सेव/सुधार करें।",
    tour_3_t: "प्रिंट होने वाली IST फीस रसीद",
    tour_3_p: "हर मैनुअल या सत्यापित ऑनलाइन भुगतान के लिए नंबर वाली Print / Save PDF रसीद अपने आप बनती है।",
    tour_4_t: "एक-प्रयास MCQ और विषयवार सटीकता",
    tour_4_p: "छात्र हर सवाल का उत्तर एक बार देता है और तुरंत सही उत्तर देखता है; कमज़ोर विषय सबसे पहले दिखते हैं।",
    tour_5_t: "ऑफलाइन और OpenAI स्टडी टूल्स",
    tour_5_p: "नोट्स पेस्ट करें और बिना API key के 5 MCQ, सारांश और 7-दिन की योजना बनाएँ।",
    tour_note: "ये स्क्रीनशॉट अलग टेस्ट डेटाबेस से काल्पनिक नामों और रिकॉर्ड्स के साथ लिए गए हैं।",
    feat_kicker: "मुख्य फ़ीचर्स",
    feat_h2: "आपका कोचिंग संस्थान रोज़ जो काम करता है, वह सब यहाँ है",
    feat_p: "नीचे दिए गए सभी फ़ीचर्स आज EduPilot AI में बने हुए हैं — हल्के, मोबाइल पर तेज़ और सुरक्षित।",
    feat_1_t: "फीस, प्रिंट रसीद और CSV लेजर",
    feat_1_p: "कोर्स फीस, जमा रकम और बकाया ट्रैक करें। डुप्लीकेट टोकन सुरक्षा और ओवरपेमेंट लॉक के साथ Cash/UPI/Bank एंट्री करें या Razorpay से ऑनलाइन लिंक बनाएँ।",
    feat_2_t: "द्विभाषी AI Studio (EN / हिन्दी)",
    feat_2_p: "बिना API key के नोट्स सारांश, 5 MCQ और 7-दिन की योजना बनाएँ। विस्तृत डाउट समझाने के लिए OpenAI जोड़ें।",
    feat_3_t: "तेज़ हाज़िरी और 7-दिन का ट्रेंड",
    feat_3_p: "बैच और तारीख चुनें, सेकंडों में Present/Absent लगाएँ और डैशबोर्ड पर पिछले 7 दिनों का ग्राफ़ देखें।",
    feat_4_t: "बैच, एडमिशन और सीट सीमा",
    feat_4_p: "शिक्षक असाइन करें, 10 अंकों का भारतीय मोबाइल नंबर सत्यापित करें, नाम से खोजें और प्लान सीट सीमा संभालें।",
    feat_5_t: "क्लासरूम नोट्स और MCQ अभ्यास",
    feat_5_p: "बैच के लिए नोट्स और 4 विकल्पों वाले MCQ प्रकाशित करें। एक बार उत्तर और विषयवार सटीकता देखें।",
    feat_6_t: "सहमति-आधारित SMS और WhatsApp रिमाइंडर",
    feat_6_p: "Twilio जुड़ने पर स्पष्ट अनुमति के साथ एकल या बल्क फीस रिमाइंडर और अभिभावक अनुपस्थिति अलर्ट भेजें — 24 घंटे की सुरक्षा और डिलीवरी वेबहुक के साथ।",
    feat_7_t: "परीक्षा, अंक और रिपोर्ट कार्ड",
    feat_7_p: "ऑफ़लाइन टेस्ट के अंक दर्ज करें या टाइम्ड ऑनलाइन MCQ परीक्षा चलाएँ — ऑटो रैंकिंग, प्रतिशत और प्रिंट होने वाला रिपोर्ट कार्ड।",
    feat_8_t: "PDF नोट्स, होमवर्क और नोटिस बोर्ड",
    feat_8_p: "सुरक्षित PDF/इमेज अटैचमेंट, वीडियो लिंक, पिन की गई सूचनाएँ और छात्र सबमिशन + ग्रेडिंग के साथ होमवर्क।",
    feat_9_t: "इंक्वायरी CRM, ID कार्ड और टाइमटेबल",
    feat_9_p: "फ़ॉलो-अप के साथ लीड्स ट्रैक करें, 1 क्लिक में छात्र बनाएँ, CSV बल्क इम्पोर्ट, ID कार्ड प्रिंट, टाइमटेबल ओवरलैप जाँच और छुट्टियाँ सेट करें।",
    roles_kicker: "भूमिका-आधारित पोर्टल",
    roles_h2: "एक ऐप, चार स्पष्ट अनुभव",
    roles_p: "हर लॉगिन को केवल अपनी भूमिका और बैच से जुड़ा डेटा दिखता है।",
    role_owner: "Owner",
    role_teacher: "शिक्षक",
    role_student: "छात्र",
    role_parent: "अभिभावक",
    role_owner_t: "इंस्टीट्यूट Owner डैशबोर्ड",
    role_owner_p: "एडमिशन, फीस, स्टाफ खाते, बिलिंग प्लान, अनुमति लॉग और CSV एक्सपोर्ट पर पूरा नियंत्रण।",
    role_teacher_t: "शिक्षक पोर्टल",
    role_teacher_p: "केवल अपने निर्धारित बैच की हाज़िरी, नोट्स, MCQ और AI Studio — बिलिंग या फीस डेटा से पूरी तरह अलग।",
    role_student_t: "छात्र पोर्टल",
    role_student_p: "अपनी हाज़िरी, बैच नोट्स, MCQ अभ्यास, विषयवार सटीकता और रसीदें मोबाइल पर देखें।",
    role_parent_t: "अभिभावक पोर्टल",
    role_parent_p: "बिना बार-बार कॉल किए बच्चे की हाज़िरी, नोट्स, परिणाम और फीस रसीदें देखें।",
    price_kicker: "सरल प्लान",
    price_h2: "मुफ़्त शुरू करें, संस्थान बढ़ने के साथ प्लान बढ़ाएँ",
    price_p: "मासिक प्लान भारतीय रुपये (₹) में। सदस्यता समाप्त होने पर भी पुराना डेटा सुरक्षित रहता है।",
    plan_trial: "फ्री ट्रायल",
    plan_free_span: "/सीमा तक मुफ़्त",
    plan_mo: "/माह",
    plan_popular: "सबसे लोकप्रिय",
    plan_cta: "शुरू करें",
    price_note: "नोट: ऑनलाइन सब्सक्रिप्शन पेमेंट प्लेटफ़ॉर्म Razorpay जुड़ने पर सक्रिय होगा। सामान्य फीस रिकॉर्डिंग, हाज़िरी, नोट्स, MCQ और लोकल स्टडी टूल्स बिना key चलते हैं।",
    faq_kicker: "सामान्य सवाल",
    faq_h2: "शुरू करने से पहले अक्सर पूछे जाने वाले सवाल",
    faq_1_q: "क्या EduPilot AI चलाने के लिए OpenAI, Razorpay या Twilio की ज़रूरत है?",
    faq_1_a: "नहीं। एडमिशन, बैच, हाज़िरी, मैनुअल फीस, प्रिंट रसीद, CSV एक्सपोर्ट, नोट्स, MCQ और लोकल AI Studio टूल्स बिना किसी API key के काम करते हैं।",
    faq_2_q: "क्या मेरे संस्थान का डेटा बाकी संस्थानों से अलग रहता है?",
    faq_2_a: "हाँ। हर क्वेरी संस्थान ID और लॉग-इन भूमिका से सुरक्षित रूप से अलग रहती है।",
    faq_3_q: "क्या छात्र और अभिभावक के अलग-अलग लॉगिन बनते हैं?",
    faq_3_a: "हाँ। Owner Accounts से छात्र और अभिभावक दोनों के अलग खाते बनाकर सही बच्चे से लिंक करता है।",
    faq_4_q: "क्या यह मोबाइल और डार्क मोड में चलता है?",
    faq_4_a: "हाँ। मोबाइल मेन्यू, डार्क/लाइट थीम और PWA सपोर्ट पहले से शामिल है।",
    faq_5_q: "30 छात्रों की फ्री ट्रायल सीमा पूरी होने पर क्या होता है?",
    faq_5_a: "नए एडमिशन रुकते हैं, लेकिन सभी पुराने छात्र, हाज़िरी, नोट्स और रसीदें पूरी तरह उपलब्ध रहती हैं।",
    cta_kicker: "तैयार हैं?",
    cta_h2: "आज ही अपना कोचिंग संस्थान EduPilot AI पर लाएँ।",
    cta_p: "मिनटों में पहला बैच बनाएँ, एडमिशन लें, हाज़िरी लगाएँ और साफ़ रसीदें बनाएँ।",
    cta_primary: "अपना संस्थान रजिस्टर करें →",
    foot_sub: "आधुनिक कोचिंग संस्थानों के लिए शांत, मल्टी-टेनेंट ऑपरेटिंग सिस्टम।",
  };

  const langBtn = document.getElementById("lp-lang-toggle");
  const i18nNodes = Array.from(document.querySelectorAll("[data-i18n]"));
  const EN = new Map();
  for (const el of i18nNodes) EN.set(el, el.textContent);

  const applyLang = (lang) => {
    const isHi = lang === "hi";
    document.documentElement.lang = isHi ? "hi" : "en";
    for (const el of i18nNodes) {
      const key = el.dataset.i18n;
      el.textContent = isHi && HI[key] ? HI[key] : EN.get(el);
    }
    if (langBtn) {
      langBtn.textContent = isHi ? "English" : "हिन्दी";
      langBtn.setAttribute(
        "aria-label",
        isHi ? "Switch language to English" : "Switch language to Hindi"
      );
    }
    try {
      localStorage.setItem("lpLang", isHi ? "hi" : "en");
    } catch (_) {}
  };

  let initialLang = "en";
  try {
    if (localStorage.getItem("lpLang") === "hi") initialLang = "hi";
  } catch (_) {}
  if (initialLang === "hi") applyLang("hi");

  langBtn?.addEventListener("click", () => {
    const next = document.documentElement.lang === "hi" ? "en" : "hi";
    applyLang(next);
  });
})();
