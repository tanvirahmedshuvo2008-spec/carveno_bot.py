import os
import random
import requests
import feedparser
from datetime import datetime

# Environment Variables
FB_PAGE_ID = os.environ.get("FB_PAGE_ID")
FB_GROUP_ID = os.environ.get("FB_GROUP_ID")
FB_PAGE_ACCESS_TOKEN = os.environ.get("FB_PAGE_ACCESS_TOKEN")

# Fallback dynamic factual content for Dhaka Automotive
THEME_MATRIX = {
    0: { # Monday - Commute & Fuel Efficiency
        "page_title": "Dhaka Commute & Hybrid Fuel Efficiency Guide",
        "page_body": "Optimize your daily Dhaka commute with these practical hybrid driving techniques:\n\n• Maintain smooth acceleration to stay in EV mode longer in heavy Dhaka traffic.\n• Use 'B' or regenerative braking mode during bumper-to-bumper stops on Kazi Nazrul Islam Ave or Mirpur Road.\n• Keep tire pressure at manufacturer specs (typically 32-35 PSI) to cut rolling resistance.\n• Periodically inspect hybrid cooling fan filters (often under rear passenger seats in JDM cars like Aqua/Prius).\n• Turn off AC during long standstill idles if possible to preserve battery state-of-charge.",
        "group_title": "ঢাকার জ্যামে হাইব্রিড গাড়ির মাইলেজ বাড়ানোর কার্যকরী টিপস! 🚗⛽",
        "group_body": "আসসালামু আলাইকুম ঢাকার কার লাভাররা! সোমবারের জ্যামে হাইব্রিড গাড়ির মাইলেজ বাড়ানোর ৩টি পরীক্ষিত নিয়ম:\n\n1️⃣ জ্যামে গাড়ি অলস দাঁড়িয়ে থাকলে অযথাই ইভি মোড ড্রেন না করে স্মুথলি ব্রেক ইউজ করুন (Regenerative braking)।\n2️⃣ Aqua, Prius বা Axio Hybrid-এর পেছনের সিটের নিচের Hybrid Cooling Fan ফিল্টার নিয়মিত পরিষ্কার রাখুন। ময়লা জমলে ব্যাটারি গরম হয়ে মাইলেজ কমে যায়।\n3️⃣ টায়ার প্রেসার ৩২-৩৫ পিএসআই-তে রাখুন। লো প্রেশারে ফুয়েল বেশি খরচ হয়।\n\nআপনার গাড়িতে ঢাকার জ্যামে এখন কত মাইলেজ পাচ্ছেন? কমেন্টে শেয়ার করুন!",
        "group_poll": "আপনার হাইব্রিড গাড়িতে ঢাকায় প্রতি লিটারে কত কিলোমিটার মাইলেজ পাচ্ছেন?\n[ ] ১০-১২ কিমি/লিটার\n[ ] ১৩-১৫ কিমি/লিটার\n[ ] ১৬+ কিমি/লিটার\n[ ] হাইব্রিড না, নরমাল পেট্রোল/অক্টেন"
    },
    1: { # Tuesday - Technical Maintenance
        "page_title": "Essential JDM Vehicle Maintenance Checkpoints",
        "page_body": "Keep your reconditioned vehicle performing reliably with these essential technical checks:\n\n• Engine Oil: Replace every 5,000 km with recommended viscosity (0W-20 for JDM hybrids, 5W-30 for non-hybrids).\n• CVT Fluid: Replace CVT transmission fluid every 30,000 - 40,000 km. JDM gearboxes are highly sensitive to fluid degradation.\n• Coolant: Ensure Toyota Super Long Life Coolant (SLLC) or equivalent is used; never use plain tap water.\n• Cabin & Air Filters: Replace every 10,000 km given Dhaka's high dust density.",
        "group_title": "জেডিএম গাড়ির আয়ু বাড়ানোর জরুরি মেইনটেন্যান্স টিপস 🛠️⚙️",
        "group_body": "আসসালামু আলাইকুম বন্ধুরা! রিকন্ডিশন্ড জেডিএম (JDM) গাড়ির সুস্থতার জন্য প্রতি সপ্তাহের কিছু সাধারণ কিন্তু অতি জরুরি বিষয়:\n\n🔧 ইঞ্জিন অয়েল: হাইব্রিড গাড়ির জন্য 0W-20 এবং রেগুলার গাড়ির জন্য 5W-30 গ্রেডের সঠিক অয়েল ৫,০০০ কিমি পর পর বদলে নিন।\n🔧 CVT ফ্লুইড: ঢাকার গরমে আর জ্যামে প্রতি ৩০,০০০-৪০,০০০ কিমি পর পর সিভিটি অয়েল বদলানো মাস্ট!\n🔧 কুল্যান্ট: ভুলেও ট্যাপের পানি দেবেন না, সবসময় ভালো গ্রেডের কুল্যান্ট ব্যবহার করুন।\n\nআপনার গাড়ির শেষ কবে ইঞ্জিন অয়েল বা CVT ফ্লুইড বদলেছেন? কোনো বিশ্বস্ত মেকানিকের খোঁজ লাগলে কমেন্টে জানান!",
        "group_poll": "গাড়ির মেইনটেন্যান্স সাধারণত কোথায় করান?\n[ ] অনুমোদিত ওয়ার্কশপ / সার্ভিস সেন্টার\n[ ] পরিচিত বিশ্বস্ত লোকাল মেকানিক\n[ ] নিজেই ছোটখাটো কাজ দেখে নিই\n[ ] যখন যেখানে সুবিধা হয়"
    },
    2: { # Wednesday - Industry & Market News
        "page_title": "Bangladesh Automotive Market & Reconditioned Import Insights",
        "page_body": "Key insights on Bangladesh's automotive import landscape and reconditioned market trends:\n\n• Reconditioned cars (especially Toyota Axio, Fielder, Noah, Grace) continue to account for the majority of private vehicle imports through Chittagong and Mongla ports.\n• Customs valuation relies on Japanese auction sheets, grade verification, and year-of-manufacture depreciation schedules.\n• Hybrid vehicle tax incentives introduced in recent fiscal budgets keep fuel-efficient options highly competitive.\n• Buyers are strongly advised to verify Japanese auction sheets directly via JUMVEA or verified auction databases before purchase.",
        "group_title": "রিকন্ডিশন্ড গাড়ির অকশন শিট আর মার্কেট আপডেট 📄🚗",
        "group_body": "ঢাকার কার লাভাররা! গাড়ি কেনার আগে অকশন শিট (Auction Sheet) ভেরিফাই করা কেন সবচেয়ে জরুরি?\n\n🔍 জাপানি অকশন গ্রেড (যেমন: 3.5, 4, 4.5, R) এবং প্রকৃত কিলোমিটার রিডিং অবশ্যই অনলাইন ডাটাবেজে মিলিয়ে নিন।\n🔍 অনেক সময় মিটার টেম্পারিং বা অ্যাক্সিডেন্ট হিস্ট্রি লুকানো থাকে, যা কেবল অকশন শিট চেক করলেই ধরা পড়ে।\n🔍 মংলা ও চট্টগ্রাম পোর্টে আসা রিকন্ডিশন্ড গাড়ির শুল্ক বা ট্যাক্স হিসেব নির্ভর করে গাড়িটির বয়স ও সিসি-র ওপর।\n\nআপনি কি গাড়ি কেনার আগে অকশন শিট নিজে ভেরিফাই করেন? কোনো প্রশ্ন থাকলে কমেন্টে লিখুন!",
        "group_poll": "গাড়ি কেনার সময় আপনার কাছে সবচেয়ে গুরুত্বপূর্ণ কোনটি?\n[ ] অকশন গ্রেড ও জেনুইন মাইলেজ\n[ ] বাজেট ও রিসেল ভ্যালু\n[ ] গাড়ির লুক ও ইন্টেরিয়র ফিচারস\n[ ] ফুয়েল এফিশিয়েন্সি / মাইলেজ"
    },
    3: { # Thursday - Car Trivia Quiz
        "page_title": "Automotive Engineering Trivia: Regenerative Braking Systems",
        "page_body": "How Regenerative Braking works in modern Hybrid Electric Vehicles (HEVs):\n\n• When you decelerate or press the brake pedal, the electric motor reverses direction, acting as a generator.\n• Kinetic energy that would normally be wasted as heat through friction brakes is captured and converted into electricity.\n• This electrical energy is sent directly back to the high-voltage hybrid battery pack.\n• Friction brakes (pads and rotors) are engaged primarily during hard braking or below 10 km/h, extending brake life significantly.",
        "group_title": "বৃহস্পতিবারের কার কুইজ: দেখি কার নলেজ কেমন! 🧠🏎️",
        "group_body": "আসসালামু আলাইকুম কার উৎসাহী ভাইয়েরা! বৃহস্পতিবারের কুইজে অংশ নিন:\n\nপ্রশ্ন: হাইব্রিড গাড়ির 'Regenerative Braking' সিস্টেমের মূল কাজ কী?\n\n১️⃣ ব্রেক করার সময় গতিশক্তিকে বিদ্যুৎ শক্তিতে রূপান্তর করে ব্যাটারি চার্জ করা।\n২️⃣ ব্রেক প্যাড দ্রুত ঠান্ডা রাখা।\n৩️⃣ গাড়ির হর্স পাওয়ার বাড়ানো।\n৪️⃣ ব্রেকের মাধ্যমে ইঞ্জিন অয়েল রিফিল করা।\n\nসঠিক উত্তর কোনটা মনে হয়? ঝটপট কমেন্টে জানান! দেখি কার কার উত্তর সঠিক হয়!",
        "group_poll": "সঠিক উত্তর কোনটি?\n[ ] অপশন ১: ব্যাটারি চার্জ করা (Kinetic to Electric)\n[ ] অপশন ২: ব্রেক প্যাড ঠান্ডা রাখা\n[ ] অপশন ৩: হর্স পাওয়ার বাড়ানো\n[ ] অপশন ৪: ইঞ্জিন অয়েল রিফিল করা"
    },
    4: { # Friday - Weekend Drive & Safety
        "page_title": "Pre-Weekend Vehicle Safety & Inspection Checklist",
        "page_body": "Planning a weekend trip outside Dhaka or a long drive on the highway? Check these vital points before hitting the road:\n\n• Fluid Levels: Inspect engine oil, coolant, brake fluid, and windshield washer fluid.\n• Tires & Spare: Check all tire treads, inflation pressure, and inspect the spare tire (donut/full-size) and jack kit.\n• Lights & Signals: Verify headlights, high beams, brake lights, indicators, and hazards are functional.\n• Battery Voltage: Check terminal connections for corrosion or loose cables.\n• Emergency Kit: Ensure a reflective warning triangle, basic tools, and first aid are on board.",
        "group_title": "উইকেন্ড লং ড্রাইভের আগে গাড়ির ৫টি জরুরি চেকআপ! 🛣️🚙",
        "group_body": "আসসালামু আলাইকুম কার লাভাররা! শুক্রবারের ছুটির দিনে ঢাকার বাইরে বা পূর্বাচল ৩০০ ফিটে লং ড্রাইভে বের হওয়ার আগে অবশ্যই এই ৫টি জিনিস চেক করে নিন:\n\n1️⃣ টায়ার ও স্পেয়ার চাকা: চাকার হাওয়া এবং স্পেয়ার চাকার প্রেশার ঠিক আছে কিনা দেখুন।\n2️⃣ ফ্লুইড লেভেল: কুল্যান্ট, ইঞ্জিন অয়েল ও ব্রেক অয়েল চেক করুন।\n3️⃣ লাইটিং: হেডলাইট, ব্যাকলাইট ও ইন্ডিকেটর ঠিকঠাক জ্বলছে কিনা দেখে নিন।\n4️⃣ ব্রেক টেস্ট: কোনো অস্বাভাবিক আওয়াজ বা ব্রেক নরম লাগছে কিনা খেয়াল করুন।\n\nআজকে কে কোথায় লং ড্রাইভে বের হচ্ছেন? গাড়ির ছবি কমেন্টে শেয়ার করুন!",
        "group_poll": "উইকেন্ডে আপনার পছন্দের ড্রাইভ ডেস্টিনেশন কোনটি?\n[ ] পূর্বাচল এক্সপ্রেসওয়ে / ৩০০ ফিট\n[ ] মাওয়া এক্সপ্রেসওয়ে / পদ্মা সেতু\n[ ] সাভার / জাহাঙ্গীরনগর / ধামরাই\n[ ] ঢাকার ভেতরেই কোনো শান্ত ক্যাফে"
    },
    5: { # Saturday - Market Buying Advice
        "page_title": "Comparative Guide: Compact JDM Sedans vs Crossovers",
        "page_body": "Evaluating your options in the Bangladeshi pre-owned market:\n\n• Toyota Axio / Premio: Timeless reliability, abundant spare parts availability, low maintenance, and strong resale value.\n• Honda Grace: High fuel economy (Sport Hybrid i-DCD), responsive handling, dual-clutch transmission engagement.\n• Compact Crossovers (e.g. Toyota C-HR, Honda Vezel, Nissan X-Trail): Higher ground clearance suited for rainy seasons and waterlogged streets, versatile cargo capacity.\n• Advice: Prioritize ground clearance if commuting through waterlogged areas; prioritize sedans for peak comfort and optimal fuel economy.",
        "group_title": "গাড়ি কেনার সঠিক গাইড: সেডান নাকি কমপ্যাক্ট ক্রসওভার? 🤔🚗",
        "group_body": "আসসালামু আলাইকুম ভাইয়েরা! শনিবারে যারা নতুন গাড়ি কেনার প্ল্যান করছেন:\n\n🚗 Toyota Axio/Premio: চিরচেনা নির্ভরযোগ্যতা, পার্টস সহজলভ্য, দারুণ রিসেল ভ্যালু।\n🚗 Honda Grace Hybrid: আকর্ষণীয় লুক, ফুয়েল এফিশিয়েন্ট এবং বাজেট ফ্রেন্ডলি।\n🚗 Compact Crossover (Vezel/C-HR): ঢাকার বর্ষার পানি ও খারাপ রাস্তার জন্য হাই গ্রাউন্ড ক্লিয়ারেন্স।\n\nআপনার হিসেবে ঢাকার রাস্তায় পরিবারের জন্য সেরা চয়েস কোনটি? নিচে ভোট দিন এবং কমেন্টে কারণ জানান!",
        "group_poll": "আপনার পছন্দের ক্যাটাগরি কোনটি?\n[ ] ক্লাসিক সেডান (Axio / Premio / Grace)\n[ ] কমপ্যাক্ট ক্রসওভার / SUV (Vezel / C-HR / Raize)\n[ ] ফ্যামিলি এমপিভি (Noah / Esquire / Freed)\n[ ] বাজেট হ্যাচব্যাক (Aqua / Vitz)"
    },
    6: { # Sunday - Technical Troubleshooting Q&A
        "page_title": "Troubleshooting Common Dashboard Warning Lights",
        "page_body": "Understanding critical warning indicators in JDM and modern vehicles:\n\n• Check Engine Light: Indicates emissions, sensor, or powertrain faults. Scan OBD-II for diagnostic codes.\n• Hybrid System Warning: Frequently caused by inverter cooling malfunction, high-voltage battery cell imbalance, or blocked battery cooling vents.\n• ABS / Traction Control: Usually triggered by a faulty wheel speed sensor or worn brake system components.\n• Battery/Charging Light: Alternator or 12V auxiliary battery failure. Do not ignore in hybrid vehicles, as the 12V battery powers the ECU.",
        "group_title": "গাড়ির ড্যাশবোর্ডের ওয়ার্নিং লাইট ও সমস্যার সমাধান! ⚠️🔧",
        "group_body": "আসসালামু আলাইকুম বন্ধুরা! রবিবারের আড্ডায় গাড়ির সাধারণ কিছু সমস্যা নিয়ে কথা বলা যাক:\n\n⚠️ Check Engine Light: এটি জ্বললে অবহেলা না করে OBD-II স্ক্যানার দিয়ে ফল্ট কোড চেক করান।\n🔋 Hybrid System Warning: বেশিরভাগ সময় হাইব্রিড ব্যাটারির কুলিং ফ্যান ব্লক হলে বা ইনভার্টার ওভারহিট হলে এটি আসে।\n🛑 ABS Light: হুইল স্পিড সেন্সর ময়লা হলে বা নষ্ট হলে ব্রেকিংয়ের এই ওয়ার্নিং আসে।\n\nআপনার গাড়িতে ইদানীং কোনো মেকানিক্যাল সমস্যা বা ওয়ার্নিং লাইট দেখাচ্ছে কি? কমেন্টে জানান, সবাই মিলে সমাধান খোঁজার চেষ্টা করি!",
        "group_poll": "আপনার গাড়িতে কখনো ড্যাশবোর্ডে ওয়ার্নিং লাইট এসেছে?\n[ ] হ্যাঁ, চেক ইঞ্জিন লাইট এসেছিল\n[ ] হ্যাঁ, হাইব্রিড সিস্টেম ওয়ার্নিং এসেছিল\n[ ] কখনও আসেনি, আলহামদুলিল্লাহ\n[ ] ছোটখাটো সেন্সর ইস্যু এসেছিল"
    }
}

def fetch_automotive_news():
    feeds = [
        "https://www.jalopnik.com/rss",
        "https://feeds.feedburner.com/jalopnik/full",
        "https://www.autocar.co.uk/rss"
    ]
    for url in feeds:
        try:
            feed = feedparser.parse(url)
            if feed.entries:
                entry = feed.entries[0]
                title = entry.title
                summary = entry.get('summary', '')[:200] + "..."
                link = entry.link
                return f"Latest Global Auto News: {title}\n{summary}\nSource: {link}"
        except Exception:
            continue
    return None

def post_to_fb(endpoint, data):
    url = f"https://graph.facebook.com/v20.0/{endpoint}"
    payload = {**data, "access_token": FB_PAGE_ACCESS_TOKEN}
    try:
        response = requests.post(url, json=payload, timeout=15)
        res_json = response.json()
        print(f"Post to {endpoint}: Status {response.status_code}, Response: {res_json}")
        return response.status_code == 200
    except Exception as e:
        print(f"Error posting to {endpoint}: {e}")
        return False

def main():
    if not FB_PAGE_ID or not FB_PAGE_ACCESS_TOKEN or not FB_GROUP_ID:
        print("Missing environment variables. Check FB_PAGE_ID, FB_PAGE_ACCESS_TOKEN, FB_GROUP_ID.")
        return

    day_idx = datetime.now().weekday()
    theme = THEME_MATRIX.get(day_idx, THEME_MATRIX[0])
    news = fetch_automotive_news()

    # --- Destination 1: Facebook Page (100% English, News & Industry Factual) ---
    page_msg = f"📌 {theme['page_title']}\n\n{theme['page_body']}\n\n"
    if news:
        page_msg += f"📰 INDUSTRY UPDATE:\n{news}\n\n"
    page_msg += "Stay tuned for daily reconditioned automotive insights.\n\n#CarvenoBD #DhakaCars #BangladeshAutomotive #JDMCulture #PreOwnedCars #ReconditionedCars #CarNews #ToyotaBangladesh #CarEnthusiast #AutomotiveBD #DhakaTraffic #DriveDhaka #BangladeshCars"

    page_payload = {"message": page_msg}
    post_to_fb(f"{FB_PAGE_ID}/feed", page_payload)

    # --- Destination 2: Facebook Group (Conversational Banglish/Bengali, Community Poll & Q&A) ---
    group_msg = f"📢 {theme['group_title']}\n\n{theme['group_body']}\n\n🗳️ আজকের পোল:\n{theme['group_poll']}\n\n#CarvenoBDOfficial #CarCultureBD #DhakaCars #DhakaTraffic #CarEnthusiastsBD #BanglaCarLover #JDM_Bangladesh #CarsOfDhaka #BangladeshCarCulture #CarCareBD #PreOwnedCarsBD"
    
    group_payload = {"message": group_msg}
    post_to_fb(f"{FB_GROUP_ID}/feed", group_payload)

if __name__ == "__main__":
    main()
