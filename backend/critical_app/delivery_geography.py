"""Resolve documented delivery destinations using bounded official reference data."""

from dataclasses import dataclass
import re


STATE_DIRECTORY = "https://www.india.gov.in/directory/web-directory/state-uts"
HINDI_STATE_DIRECTORY = "https://www.myscheme.gov.in/hi/search/state/all-states"
TARGET_STATES = {
    "Punjab": "punjab",
    "Chandigarh": "chandigarh",
    "Himachal Pradesh": "himachal-pradesh",
    "Jammu and Kashmir": "jammu-and-kashmir",
    "Haryana": "haryana",
    "Uttarakhand": "uttarakhand",
}
OUTSIDE_STATES = (
    "Andaman and Nicobar Islands", "Andhra Pradesh", "Arunachal Pradesh", "Assam",
    "Bihar", "Chhattisgarh", "Dadra and Nagar Haveli and Daman and Diu", "Delhi",
    "Goa", "Gujarat", "Jharkhand", "Karnataka", "Kerala", "Ladakh", "Lakshadweep",
    "Madhya Pradesh", "Maharashtra", "Manipur", "Meghalaya", "Mizoram", "Nagaland",
    "Odisha", "Puducherry", "Rajasthan", "Sikkim", "Tamil Nadu", "Telangana",
    "Tripura", "Uttar Pradesh", "West Bengal",
)
STATE_ALIASES = {
    "jammu & kashmir": "Jammu and Kashmir",
    "uttaranchal": "Uttarakhand",
    "new delhi": "Delhi",
    "nct of delhi": "Delhi",
    "orissa": "Odisha",
    "pondicherry": "Puducherry",
    "gujrat": "Gujarat",
    "chhatisgarh": "Chhattisgarh",
    "tamilnadu": "Tamil Nadu",
    "andaman & nicobar": "Andaman and Nicobar Islands",
    "andaman and nicobar": "Andaman and Nicobar Islands",
    "andaman & nicobar islands": "Andaman and Nicobar Islands",
    "andaman & nicobar administration": "Andaman and Nicobar Islands",
    "andaman and nicobar administration": "Andaman and Nicobar Islands",
}
STATE_NAMES = {name.casefold(): name for name in (*TARGET_STATES, *OUTSIDE_STATES)} | STATE_ALIASES
HINDI_STATE_NAMES = {
    "पंजाब": "Punjab",
    "चंडीगढ़": "Chandigarh",
    "हिमाचल प्रदेश": "Himachal Pradesh",
    "जम्मू और कश्मीर": "Jammu and Kashmir",
    "हरियाणा": "Haryana",
    "उत्तराखंड": "Uttarakhand",
    "उत्तराखण्ड": "Uttarakhand",
    "उत्तर प्रदेश": "Uttar Pradesh",
}
STATE_ABBREVIATIONS = {"hp": "Himachal Pradesh", "j&k": "Jammu and Kashmir"}
DISTRICTS = {
    "Punjab": (
        "https://int.interface.punjab.gov.in/",
        "Amritsar|Barnala|Bathinda|Faridkot|Fatehgarh Sahib|Fazilka|Ferozepur|Gurdaspur|Hoshiarpur|"
        "Jalandhar|Kapurthala|Ludhiana|Malerkotla|Moga|Mohali|Pathankot|Patiala|Rupnagar|"
        "Sahibzada Ajit Singh Nagar|SAS Nagar|Sri Muktsar Sahib|Tarn Taran",
    ),
    "Assam": ("https://gad.assam.gov.in/about-us/divisions-0", "Sonitpur|Tinsukia"),
    "Gujarat": ("https://gandhinagar.nic.in/", "Gandhinagar"),
    "Karnataka": ("https://uttarakannada.nic.in/en/", "Uttara Kannada"),
    "Ladakh": ("https://ladakh.s3waas.gov.in/", "Leh"),
    "Rajasthan": ("https://rajswasthya.rajasthan.gov.in/link/districtrop.php", "Barmer|Bikaner|Jaisalmer|Jodhpur"),
    "Haryana": (
        "https://www.haryana.gov.in/districts/",
        "Ambala|Bhiwani|Charkhi Dadri|Faridabad|Gurugram|Hisar|Jhajjar|Jind|Kaithal|Karnal|"
        "Kurukshetra|Mahendragarh|Palwal|Panchkula|Panipat|Rewari|Rohtak|Sirsa|Sonipat|Yamunanagar",
    ),
    "Himachal Pradesh": (
        "https://himachal.nic.in/revenue/Content/MenuContent?qs=3fyhxH9mXj1t6SpSu%2FsU%2Fw%3D%3D",
        "Bilaspur|Chamba|Hamirpur|Kangra|Kinnaur|Kullu|Mandi|Shimla|Sirmour|Solan|Una",
    ),
    "Uttarakhand": (
        "https://uttarakhand.s3waas.gov.in/",
        "Almora|Bageshwar|Chamoli|Champawat|Dehradun|Haridwar|Nainital|Pauri Garhwal|"
        "Pithoragarh|Rudraprayag|Tehri Garhwal|Udham Singh Nagar|Uttarkashi",
    ),
    "Jammu and Kashmir": (
        "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2205871&lang=1&reg=1",
        "Anantnag|Doda|Ganderbal|Jammu|Kathua|Kishtwar|Kulgam|Kupwara|Pulwama|Rajauri|Ramban|Reasi|Samba|Srinagar|Udhampur",
    ),
}
# These names also appear as districts in other states. An explicit state may disambiguate them.
AMBIGUOUS_DISTRICTS = {"Bilaspur", "Hamirpur", "Chamba", "Mandi", "Srinagar", "Una"}
AIIMS = r"\b(?:aiims|all india institute of medical sciences)\b"
PGIMER = r"\b(?:pgimer|post ?graduate institute of medical education (?:and|&) research)\b"
CAMPUS_REFERENCES = (
    ("AIIMS Bilaspur", "Himachal Pradesh", "Bilaspur", AIIMS,
     r"\bchangar palasi(?:a|yan)\b|\baiims[ ,.-]+bilaspur\b",
     "https://hpbilaspur.nic.in/service/aiims-bilaspur-h-p/", ("174001", "174037")),
    ("AIIMS Rishikesh", "Uttarakhand", "Dehradun", AIIMS,
     r"\brishikesh\b|\b(?:virbhadra|veerbhadra)\b",
     "https://aiimsrishikesh.edu.in/a1_1/?page_id=11920", ("249203",)),
    ("AIIMS Satellite Centre Kichha", "Uttarakhand", "Udham Singh Nagar", AIIMS,
     r"\bki(?:chh|cch|ch)a\b",
     "https://uktenders.gov.in/nicgep/app?component=%24DirectLink&page=FrontEndLatestActiveTenders&service=direct&sp=Sq1nMnIEgWVAHzcvZ%2FckJ%2FQ%3D%3D",
     ("263148",)),
    ("AIIMS Bathinda", "Punjab", "Bathinda", AIIMS, r"\bbathinda\b",
     "https://www.aiimsbathinda.edu.in/Enquiry.aspx", ("151001",)),
    ("AIIMS Awantipora", "Jammu and Kashmir", "Pulwama", AIIMS, r"\bawantipora\b",
     "https://pulwama.nic.in/", ()),
    ("AIIMS Jammu", "Jammu and Kashmir", "Samba", AIIMS, r"\b(?:jammu|vijaypur|samba)\b",
     "https://www.aiimsjammu.edu.in/open-jobs-new/", ("184120",)),
    ("AIIMS Rewari", "Haryana", "Rewari", AIIMS, r"\b(?:rewari|majra)\b",
     "https://rewari.nic.in/", ("123102",)),
    ("AIIMS Raipur", "Chhattisgarh", "Raipur", AIIMS, r"\b(?:aiims|medical sciences)[ ,.-]+raipur\b|\btatibandh\b",
     "https://www.aiimsraipur.edu.in/user/contact.php", ("492099",)),
    ("National Cancer Institute, AIIMS Jhajjar", "Haryana", "Jhajjar",
     r"\b(?:national cancer institute|nci[ -]+aiims|aiims[ -]+nci)\b",
     r"\b(?:badsa|jhajjar)\b",
     "https://aiims.edu/images/pdf/tender/GeM-Bidding-7175758.pdf", ("124105",)),
    ("Maharaja Agrasen Medical College Agroha", "Haryana", "Hisar",
     r"\b(?:mamc|maharaja agrasen medical college)\b",
     r"\bagroha\b", "https://hisar.gov.in/", ("125047",)),
    ("PGIMER Chandigarh", "Chandigarh", None, PGIMER, r"\bsector[ -]*12\b",
     "https://pgimer.edu.in/PGIMER_PORTAL/PGIMERPORTAL/GlobalPages/JSP/Page_Data.jsp?dep_id=388", ("160012",)),
    ("ESIC Hospital Kala Amb", "Himachal Pradesh", "Sirmaur", r"\besic\b",
     r"\bkala amb\b", "https://www.pib.gov.in/PressReleasePage.aspx?PRID=2132375&lang=2&reg=48", ()),
    ("Regional Hospital Solan", "Himachal Pradesh", "Solan", r"\b(?:rh|regional hospital)\b",
     r"\bsolan\b", "https://hpsolan.nic.in/", ("173212",)),
    ("Civil Hospital Dehra", "Himachal Pradesh", "Kangra", r"\b(?:ch|civil hospital)\b",
     r"\bdehra\b", "https://hpkangra.nic.in/", ("177101",)),
    ("Civil Hospital Paonta Sahib", "Himachal Pradesh", "Sirmaur", r"\b(?:ch|civil hospital)\b",
     r"\bp(?:ao|oa)nta(?:\s+sahib)?\b", "https://hpsirmaur.nic.in/", ("173025",)),
    ("Civil Hospital Manali", "Himachal Pradesh", "Kullu", r"\b(?:ch|civil hospital)\b",
     r"\bmanali\b", "https://hpkullu.nic.in/", ("175131",)),
    ("Dr. Radhakrishnan Government Medical College Hamirpur", "Himachal Pradesh", "Hamirpur",
     r"\b(?:dr\.?\s*rkgmc|radhakrishnan\s+government\s+medical\s+college)\b",
     r"\bhamirpur\b", "https://hphamirpur.nic.in/", ()),
    ("Regional Hospital Reckong Peo", "Himachal Pradesh", "Kinnaur", r"\b(?:rh|regional hospital)\b",
     r"\breckong\s+peo\b", "https://hpkinnaur.nic.in/", ()),
    ("Civil Hospital Rohru", "Himachal Pradesh", "Shimla", r"\b(?:ch|civil hospital)\b",
     r"\brohru\b", "https://hpshimla.nic.in/", ("171207",)),
    ("Civil Hospital Tegubehar", "Himachal Pradesh", "Kullu", r"\b(?:ch|civil hospital)\b",
     r"\btegubehar\b", "https://hpkullu.nic.in/", ()),
    ("Dr. Rajendra Prasad Government Medical College Tanda", "Himachal Pradesh", "Kangra",
     r"\b(?:dr\.?\s*r(?:p|k)gmc|rajendra\s+prasad\s+government\s+medical\s+college)\b",
     r"\btanda\b", "https://www.rpgmc.ac.in/", ("176001",)),
    ("SLBS Government Medical College Mandi", "Himachal Pradesh", "Mandi",
     r"\b(?:slbsgmc(?:h)?|shri\s+lal\s+bahadur\s+shastri\s+government\s+medical\s+college)\b",
     r"\b(?:mandi|nerchowk)\b", "https://hpmandi.nic.in/", ("175008",)),
    ("Regional Hospital Una", "Himachal Pradesh", "Una", r"\b(?:rh|regional hospital)\b",
     r"\buna\b", "https://hpuna.nic.in/", ("174303",)),
    ("Civil Hospital Ghawandal", "Himachal Pradesh", "Bilaspur", r"\b(?:ch|civil hospital)\b",
     r"\bghawandal\b", "https://hpbilaspur.nic.in/", ()),
    ("Atal Institute of Medical Super Specialities Chamiyana", "Himachal Pradesh", "Shimla",
     r"\b(?:aimss|atal\s+institute\s+of\s+medical\s+super\s+specialities)\b",
     r"\bchamiyana\b", "https://aimss.hp.gov.in/", ()),
)
LOCALITY_REFERENCES = (
    ("Haryana", "Hisar", r"agroha", "https://hisar.gov.in/"),
    ("Punjab", "Rupnagar", r"\bnangal township\b", "https://bbmb.gov.in/citizen-charter.htm"),
    ("Jammu and Kashmir", "Baramulla", r"baramulla", "https://baramulla.nic.in/"),
    ("Assam", None, r"kamrup", "https://gad.assam.gov.in/about-us/divisions-0"),
    ("Punjab", "Sangrur", r"sangrur(?: city)?|ਸੰਗਰੂਰ|संगरूर", "https://sangrur.nic.in/about-district/"),
    ("Uttarakhand", "Pauri Garhwal", r"srinagar (?:pauri )?garhwal|श्रीनगर गढ़वाल",
     "https://pauri.nic.in/district-level-officers/"),
    ("Uttar Pradesh", "Prayagraj", r"allahabad|prayagraj", "https://prayagraj.nic.in/"),
    ("Uttar Pradesh", "Meerut", r"meerut", "https://meerut.nic.in/"),
    ("Puducherry", "Karaikal", r"karaikal", "https://karaikal.gov.in/contact-us/"),
    ("Andaman and Nicobar Islands", "South Andaman", r"\b(?:south andaman|port blair)\b",
     "https://southandaman.nic.in/tehsil/"),
    ("Rajasthan", "Sri Ganganagar", r"(?:sri ?)?ganganagar", "https://lsg.rajasthan.gov.in/pages/sm/department-page/142679/878"),
    ("Maharashtra", "Pune", r"pune(?: rural)?", "https://pune.gov.in/en/disaster-management/"),
    ("Maharashtra", "Nashik", r"nashik(?: rural)?", "https://nashik.gov.in/en/police-station-rural/"),
    ("West Bengal", "Darjeeling", r"darjeeling", "https://wb.gov.in/government-district-and-localgovt.aspx"),
    ("Telangana", "Ranga Reddy", r"ranga ?redd[yi]", "https://rangareddy.telangana.gov.in/"),
)
# Exact PINs published with an official delivery locality. Never infer a state from a PIN prefix.
POSTAL_DIRECTORY = "https://www.indiapost.gov.in/Financial/DOP_PDFFiles/PostOfficesOnline.pdf"
DELHI_HOSPITALS = "https://health.delhi.gov.in/health/delhi-government-hospitals"
CMSS_ADDRESSES = "https://www.cmss.gov.in/wp-content/uploads/2022/10/TED-3.pdf"
LUCKNOW_PINS = "https://lucknow.nic.in/std-pin-codes/"
HLL_ADDRESSES = "https://www.lifecarehll.com/contact"
DELIVERY_PINS = {
    "110029": ("Delhi", None, "https://vmmc-sjh.mohfw.gov.in/vmmc-safdarjung-hospital"),
    "110085": ("Delhi", None, DELHI_HOSPITALS),
    "110091": ("Delhi", None, DELHI_HOSPITALS),
    "110095": ("Delhi", None, DELHI_HOSPITALS),
    "124001": ("Haryana", "Rohtak", "https://rohtak.gov.in/"),
    "125047": ("Haryana", "Hisar", "https://hisar.gov.in/"),
    "143001": ("Punjab", "Amritsar", "https://amritsar.nic.in/"),
    "147001": ("Punjab", "Patiala", "https://patiala.nic.in/"),
    "151203": ("Punjab", "Faridkot", "https://faridkot.nic.in/"),
    "160015": ("Chandigarh", None, "https://chandigarh.gov.in/"),
    "160030": ("Chandigarh", None, "https://gmch.gov.in/"),
    "171001": ("Himachal Pradesh", "Shimla", "https://hpshimla.nic.in/"),
    "175008": ("Himachal Pradesh", "Mandi", "https://hpmandi.nic.in/"),
    "176001": ("Himachal Pradesh", "Kangra", "https://hpkangra.nic.in/"),
    "176310": ("Himachal Pradesh", "Chamba", "https://hpchamba.nic.in/"),
    "180001": ("Jammu and Kashmir", "Jammu", "https://jammu.nic.in/"),
    "181134": ("Jammu and Kashmir", "Samba", "https://www.aiimsjammu.edu.in/wp-content/uploads/2026/11/GeM-Bidding-10094986.pdf"),
    "181141": ("Jammu and Kashmir", "Samba", "https://samba.gov.in/public-utility-category/tehsil/"),
    "190010": ("Jammu and Kashmir", "Srinagar", "https://srinagar.gov.in/public-utility-category/colleges/"),
    "190011": ("Jammu and Kashmir", "Srinagar", "https://srinagar.gov.in/public-utility-category/hospitals/"),
    "190018": ("Jammu and Kashmir", "Srinagar", "https://srinagar.gov.in/public-utility-category/hospitals/"),
    "193103": ("Jammu and Kashmir", "Baramulla", "https://baramulla.nic.in/public-utility-category/hospitals/"),
    "201307": ("Uttar Pradesh", None, "https://lifecarehll.com/file/download/reference/f3144cefe89a60d6a1afaf7859c5076bhYaDgg"),
    "201310": ("Uttar Pradesh", "Gautam Buddha Nagar", "https://www.gims.ac.in/contact-us.html"),
    "202002": ("Uttar Pradesh", "Aligarh", "https://www.amu.ac.in/about-us/contact-amu"),
    "203001": ("Uttar Pradesh", "Bulandshahr", "https://nhm.up.gov.in/assets/site-files/Programmes/Functional%20HDUs.pdf"),
    "206122": ("Uttar Pradesh", "Auraiya", "https://auraiya.nic.in/"),
    "208002": ("Uttar Pradesh", "Kanpur Nagar", POSTAL_DIRECTORY),
    "209101": ("Uttar Pradesh", "Kanpur Dehat", "https://kanpurdehat.nic.in/"),
    "221005": ("Uttar Pradesh", "Varanasi", "https://varanasi.nic.in/public-utility-category/universities/"),
    "226001": ("Uttar Pradesh", "Lucknow", LUCKNOW_PINS),
    "226002": ("Uttar Pradesh", "Lucknow", LUCKNOW_PINS),
    "226003": ("Uttar Pradesh", "Lucknow", LUCKNOW_PINS),
    "226010": ("Uttar Pradesh", "Lucknow", LUCKNOW_PINS),
    "226014": ("Uttar Pradesh", "Lucknow", "https://www.sgpgims.org.in/Home/NC_Contact.html"),
    "231219": ("Uttar Pradesh", "Sonbhadra", POSTAL_DIRECTORY),
    "241001": ("Uttar Pradesh", "Hardoi", "https://prgi.gov.in/registration-title-details-data/12346859-c6a4-11ef-9afb-42010a970202"),
    "246174": ("Uttarakhand", "Pauri Garhwal", "https://pauri.nic.in/std-pin-codes/"),
    "246178": ("Uttarakhand", "Pauri Garhwal", "https://cdnbbsr.s3waas.gov.in/s3e0f7a4d0ef9b84b83b693bbf3feb8e6e/uploads/2025/10/202510041525989729.pdf"),
    "248001": ("Uttarakhand", "Dehradun", "https://dehradun.nic.in/"),
    "250004": ("Uttar Pradesh", "Meerut", "https://nhm.up.gov.in/uploads/5962957126046920.pdf"),
    "263139": ("Uttarakhand", "Nainital", "https://nainital.nic.in/"),
    "273008": ("Uttar Pradesh", "Gorakhpur", "https://aiimsgorakhpur.edu.in/"),
    "273013": ("Uttar Pradesh", "Gorakhpur", "https://rmrcgkp.icmr.org.in/"),
    "274304": ("Uttar Pradesh", "Kushinagar", "https://kushinagar.nic.in/public-utility-category/hospitals/"),
    "302006": ("Rajasthan", "Jaipur", POSTAL_DIRECTORY),
    "334004": ("Rajasthan", "Bikaner", POSTAL_DIRECTORY),
    "342005": ("Rajasthan", "Jodhpur", "https://aiimsjodhpur.edu.in/residents_rec/result/JR%20SELECTED%20LIST%20%282022%29-19222.pdf"),
    "360001": ("Gujarat", "Rajkot", POSTAL_DIRECTORY),
    "360003": ("Gujarat", "Rajkot", POSTAL_DIRECTORY),
    "360575": ("Gujarat", "Porbandar", POSTAL_DIRECTORY),
    "361005": ("Gujarat", "Jamnagar", POSTAL_DIRECTORY),
    "361008": ("Gujarat", "Jamnagar", POSTAL_DIRECTORY),
    "361110": ("Gujarat", "Jamnagar", POSTAL_DIRECTORY),
    "361210": ("Gujarat", "Jamnagar", POSTAL_DIRECTORY),
    "361305": ("Gujarat", "Devbhumi Dwarka", POSTAL_DIRECTORY),
    "361335": ("Gujarat", "Devbhumi Dwarka", POSTAL_DIRECTORY),
    "362001": ("Gujarat", "Junagadh", POSTAL_DIRECTORY),
    "362150": ("Gujarat", "Gir Somnath", POSTAL_DIRECTORY),
    "362560": ("Gujarat", "Gir Somnath", POSTAL_DIRECTORY),
    "363001": ("Gujarat", "Surendranagar", POSTAL_DIRECTORY),
    "363520": ("Gujarat", "Surendranagar", POSTAL_DIRECTORY),
    "363641": ("Gujarat", "Morbi", "https://morbi.nic.in/"),
    "364290": ("Gujarat", None, POSTAL_DIRECTORY),
    "365560": ("Gujarat", "Amreli", POSTAL_DIRECTORY),
    "365601": ("Gujarat", "Amreli", POSTAL_DIRECTORY),
    "370001": ("Gujarat", "Kachchh", "https://kachchh.nic.in/"),
    "370165": ("Gujarat", "Kachchh", "https://kachchh.nic.in/"),
    "370205": ("Gujarat", "Kachchh", "https://kachchh.nic.in/"),
    "370465": ("Gujarat", "Kachchh", "https://kachchh.nic.in/"),
    "380005": ("Gujarat", "Ahmedabad", "https://ongcindia.com/en/web/eng/about-ongc/contact-us-1"),
    "380008": ("Gujarat", "Ahmedabad", POSTAL_DIRECTORY),
    "380016": ("Gujarat", "Ahmedabad", POSTAL_DIRECTORY),
    "380018": ("Gujarat", "Ahmedabad", POSTAL_DIRECTORY),
    "380060": ("Gujarat", "Ahmedabad", "https://gil.gujarat.gov.in/tendercms/TenderDocs/202591715168523.pdf"),
    "382012": ("Gujarat", "Gandhinagar", "https://gandhinagar.nic.in/"),
    "382330": ("Gujarat", "Ahmedabad", "https://gil.gujarat.gov.in/tendercms/TenderDocs/202534154057848.pdf"),
    "382430": ("Gujarat", "Ahmedabad", POSTAL_DIRECTORY),
    "382845": ("Gujarat", "Gandhinagar", "https://gandhinagar.nic.in/"),
    "383001": ("Gujarat", "Sabarkantha", POSTAL_DIRECTORY),
    "384001": ("Gujarat", "Mahesana", "https://mahesana.nic.in/std-pin-codes/"),
    "384265": ("Gujarat", "Patan", CMSS_ADDRESSES),
    "384355": ("Gujarat", "Mahesana", POSTAL_DIRECTORY),
    "385340": ("Gujarat", "Patan", POSTAL_DIRECTORY),
    "385535": ("Gujarat", "Banaskantha", "https://banaskantha.nic.in/"),
    "385555": ("Gujarat", "Banaskantha", "https://banaskantha.nic.in/"),
    "387001": ("Gujarat", "Kheda", "https://kheda.nic.in/"),
    "387002": ("Gujarat", "Kheda", "https://kheda.nic.in/"),
    "387411": ("Gujarat", "Kheda", "https://kheda.nic.in/"),
    "388180": ("Gujarat", None, POSTAL_DIRECTORY),
    "388450": ("Gujarat", "Anand", "https://anand.nic.in/"),
    "389001": ("Gujarat", "Panchmahal", POSTAL_DIRECTORY),
    "389115": ("Gujarat", "Panchmahal", CMSS_ADDRESSES),
    "390001": ("Gujarat", "Vadodara", POSTAL_DIRECTORY),
    "390017": ("Gujarat", "Vadodara", "https://cdnbbsr.s3waas.gov.in/s3e0f7a4d0ef9b84b83b693bbf3feb8e6e/uploads/2026/02/20260216441858119.pdf"),
    "390021": ("Gujarat", "Vadodara", POSTAL_DIRECTORY),
    "391165": ("Gujarat", "Chhota Udaipur", POSTAL_DIRECTORY),
    "392150": ("Gujarat", "Bharuch", POSTAL_DIRECTORY),
    "393040": ("Gujarat", "Narmada", "https://narmada.nic.in/"),
    "393050": ("Gujarat", "Narmada", "https://narmada.nic.in/"),
    "393145": ("Gujarat", "Narmada", "https://narmada.nic.in/"),
    "394375": ("Gujarat", None, POSTAL_DIRECTORY),
    "394650": ("Gujarat", "Tapi", POSTAL_DIRECTORY),
    "395001": ("Gujarat", "Surat", POSTAL_DIRECTORY),
    "395003": ("Gujarat", "Surat", "https://www.suratmunicipal.gov.in/thecity/authorities"),
    "395010": ("Gujarat", "Surat", POSTAL_DIRECTORY),
    "396001": ("Gujarat", "Valsad", POSTAL_DIRECTORY),
    "396126": ("Gujarat", "Valsad", POSTAL_DIRECTORY),
    "396191": ("Gujarat", "Valsad", POSTAL_DIRECTORY),
    "396445": ("Gujarat", "Navsari", "https://navsari.nic.in/"),
    "396521": ("Gujarat", "Navsari", "https://navsari.nic.in/"),
    "400085": ("Maharashtra", "Mumbai", "https://www.barc.gov.in/"),
    "400093": ("Maharashtra", "Mumbai", POSTAL_DIRECTORY),
    "400094": ("Maharashtra", "Mumbai", "https://www.barc.gov.in/careers/vacancy532.pdf"),
    "410210": ("Maharashtra", None, "https://actrec.gov.in/governing-council"),
    "425201": ("Maharashtra", "Jalgaon", "https://jalgaon.gov.in/"),
    "440001": ("Maharashtra", "Nagpur", "https://nagpur.gov.in/"),
    "451551": ("Madhya Pradesh", "Barwani", "https://barwani.nic.in/en/std-pin-codes/"),
    "486890": ("Madhya Pradesh", "Singrauli", "https://cdnbbsr.s3waas.gov.in/s33dd13c7093362886b8ce5923426fdad4/uploads/2025/08/202508191489509449.pdf"),
    "492001": ("Chhattisgarh", "Raipur", "https://raipur.gov.in/en/std-code-and-zip-code-2/"),
    "492099": ("Chhattisgarh", "Raipur", "https://www.aiimsraipur.edu.in/user/contactofcollegenursing.php"),
    "494111": ("Chhattisgarh", "Sukma", "https://sukma.gov.in/en/public-utility-category/hospitals/"),
    "494776": ("Chhattisgarh", "Kanker", POSTAL_DIRECTORY),
    "497229": ("Chhattisgarh", "Surajpur", POSTAL_DIRECTORY),
    "521102": ("Andhra Pradesh", None, POSTAL_DIRECTORY),
    "522503": ("Andhra Pradesh", "Guntur", "https://www.aiimsmangalagiri.edu.in/"),
    "560064": ("Karnataka", "Bengaluru Urban", POSTAL_DIRECTORY),
    "571201": ("Karnataka", "Kodagu", "https://kodagu.nic.in/en/public-utility/district-hospital/"),
    "573116": ("Karnataka", "Hassan", "https://hassan.nic.in/"),
    "581400": ("Karnataka", "Uttara Kannada", "https://www.npcil.nic.in/WriteReadData/EOI/Addendum_EOI_Belgaum_24072026_01.pdf"),
    "584101": ("Karnataka", "Raichur", "https://raichur.nic.in/en/std-pin-codes/"),
    "603102": ("Tamil Nadu", "Chengalpattu", "https://www.igcar.gov.in/rti_info1.html"),
    "609602": ("Puducherry", "Karaikal", "https://karaikal.gov.in/contact-us/"),
    "620014": ("Tamil Nadu", "Tiruchirappalli", POSTAL_DIRECTORY),
    "628004": ("Tamil Nadu", None, "https://trichycustomszone.gov.in/contact-us.html"),
    "641105": ("Tamil Nadu", "Coimbatore", "https://coimbatore.nic.in/"),
    "683556": ("Kerala", "Ernakulam", HLL_ADDRESSES),
    "689711": ("Kerala", "Pathanamthitta", "https://sametham.kite.kerala.gov.in/38063"),
    "695011": ("Kerala", "Thiruvananthapuram", "https://sctimst.ac.in/about%20sctimst/Right%20to%20Information/"),
    "695012": ("Kerala", "Thiruvananthapuram", HLL_ADDRESSES),
    "700043": ("West Bengal", "Kolkata", "https://ser.indianrailways.gov.in/ministry/our-department/preview/421"),
    "700054": ("West Bengal", "Kolkata", POSTAL_DIRECTORY),
    "700091": ("West Bengal", None, "https://www.wbmsc.gov.in/contact_us.php"),
    "700097": ("West Bengal", None, "https://www.esic.gov.in/attachments/tenderfile/Annexure-07-Location-Address.pdf"),
    "700104": ("West Bengal", "South 24 Parganas", "https://mckolkata.esic.gov.in/"),
    "713209": ("West Bengal", "Paschim Bardhaman", POSTAL_DIRECTORY),
    "732141": ("West Bengal", "Malda", "https://malda.gov.in/"),
    "744104": ("Andaman and Nicobar Islands", "South Andaman", POSTAL_DIRECTORY),
    "781022": ("Assam", None, "https://esic.gov.in/attachments/tenderfile/136b29a8f77892d26b0d41df0445e54d.pdf"),
    "781101": ("Assam", None, "https://www.aiimsguwahati.ac.in/page/contact"),
    "793018": ("Meghalaya", "Shillong", "https://neigrihms.gov.in/contact.html"),
    "803213": ("Bihar", "Patna", "https://ntpctender.ntpc.co.in/NITDetails/NITs/2099"),
    "815301": ("Jharkhand", "Giridih", "https://giridih.nic.in/"),
    "834009": ("Jharkhand", "Ranchi", "https://rimsranchi.ac.in/contact.php"),
    "834010": ("Jharkhand", "Ranchi", "https://jmhidpcl.jharkhand.gov.in/aboutus.php"),
    "835210": ("Jharkhand", None, "https://khunti.nic.in/service/revenue/"),
    "848101": ("Bihar", "Samastipur", "https://samastipur.nic.in/"),
    "854105": ("Bihar", "Katihar", "https://nfr.indianrailways.gov.in/uploads/files/1750227194865-FC.pdf"),
}
# Some notices omit the town or abbreviate the institution. Require the exact
# destination PIN and its named campus before attributing a delivery to that campus.
INSTITUTIONS_BY_DELIVERY_PIN = {
    "181134": ("AIIMS Jammu", r"\b(?:aiims|all india institute of medical sciences?)[ ,.\-]+vijaypur\b",
               "https://www.aiimsjammu.edu.in/address-2/"),
    "181141": ("Community Health Centre Ramgarh", r"\b(?:community health centre|chc)[ ,.-]+ramgarh\b",
               "https://samba.gov.in/health-dept/"),
    "190011": ("Sher-i-Kashmir Institute of Medical Sciences",
               r"\bskims\b.*\bsoura\b|\bsher[- ]i[- ]kashmir institute of medical sciences\b",
               "https://www.skims.ac.in/"),
    "193103": ("Government Medical College and Associated Hospital Baramulla",
               r"\bgovernment medical college\s+(?:and|&)\s+associated hospital[ ,.-]+kanth? ?bagh[ ,.-]+baramulla\b",
               "https://mcc.admissions.nic.in/Applicant/Handler/ViewInstituteProfileDetailsDynamic.ashx?InstituteId=700761&boardId=140012621"),
    "221005": ("Institute of Medical Sciences, Banaras Hindu University",
               r"\b(?:institute of medical sciences|ims)[ ,.\-]+(?:banaras hindu university|bhu)\b",
               "https://www.bhu.ac.in/Images/files/MANUAL-4%20%282025-2026%29.pdf"),
    "700104": ("ESIC Medical College and Hospital Joka",
               r"\besic\b.*\bjoka\b|\besi[- ]pgimsr\b.*\bjoka\b",
               "https://mckolkata.esic.gov.in/"),
}
PIN_REFERENCE_OVERRIDES = {
    "174037": "https://www.aiimsbilaspur.edu.in/contact-us/",
    "184120": "https://samba.gov.in/public-utility/tehsil-vijaypur/",
}
PIN_CODE = re.compile(r"(?<![\w+])(?:pin(?:[ -]?code)?)?([1-9]\d{2})[ \u00a0]?(\d{3})(?!\w)", re.I)
CONTACT_SUFFIX = re.compile(r"\b(?:contact|mobile|phone)(?: no\.?| number)?\s*[: -]+[+\d][\d -]+$", re.I)


@dataclass(frozen=True)
class DeliveryGeography:
    status: str
    reason: str
    region_key: str | None = None
    state: str | None = None
    district: str | None = None
    pin_code: str | None = None
    institution: str | None = None
    reference_url: str | None = None


def address_text(value):
    return " ".join(value.casefold().split()).replace("–", "-").replace("—", "-")


def classify_delivery(address, office=""):
    """Classify one consignee address; a separate buyer office has no geographic weight."""
    address = re.sub(r"^\s*\*{3,}\s*", "", address)
    address = CONTACT_SUFFIX.sub("", address).strip()
    clean = address_text(address)
    codes = list(dict.fromkeys("".join(code) for code in PIN_CODE.findall(clean)))
    pin = codes[0] if len(codes) == 1 else None
    city_text = PIN_CODE.sub("", clean)
    normalized_raw = address.casefold().replace("–", "-").replace("—", "-")
    parts = [
        re.sub(r"\b(?:pin(?: ?code)?|postal code)\b\.?[: -]*$", "", part).strip(" .:-()")
        for part in re.split(r"[,;|\n()]|\s+(?:/|or|and/or)\s+", PIN_CODE.sub("", normalized_raw))
    ]
    parts = [address_text(part) for part in parts if part and address_text(part) != "india"]
    matches = []
    for names, url in ((STATE_NAMES, STATE_DIRECTORY), (HINDI_STATE_NAMES, HINDI_STATE_DIRECTORY)):
        for spelling, state in names.items():
            if spelling in parts or (parts and re.search(r"\b" + re.escape(spelling) + r"$", parts[-1])):
                matches.append((state, None, None, url, "State or union territory named in the delivery address."))

    for state, (url, names) in DISTRICTS.items():
        for district in names.split("|"):
            spelling = district.casefold()
            if district == "Rajauri":
                spelling = r"raja(?:u|o)ri"
            elif district == "Hisar":
                spelling = r"hiss?ar"
            elif district == "Ferozepur":
                spelling = r"f(?:eroze?|iroze?)pur"
            else:
                spelling = re.escape(spelling)
            explicit = re.search(r"\b(?:dist(?:rict|t)?\.?\s*[: -]+)" + spelling + r"\b", city_text)
            if not explicit and not any(re.fullmatch(spelling + r"(?: city)?", part) for part in parts):
                continue
            if district in AMBIGUOUS_DISTRICTS and not any(match[0] == state for match in matches):
                continue
            matches.append((state, district, None, url, "District named in the delivery address."))

    locality_parts = parts + [first + " " + second for first, second in zip(parts, parts[1:])]
    for state, district, locality, url in LOCALITY_REFERENCES:
        if any(re.fullmatch(locality, part) for part in locality_parts):
            matches.append((state, district, None, url, "Delivery locality is listed by its official authority."))

    if codes and all(code in DELIVERY_PINS for code in codes):
        postal_matches = [DELIVERY_PINS[code] for code in codes]
        districts = {district for _, district, _ in postal_matches}
        for state, district, url in postal_matches:
            matches.append((state, district if len(districts) == 1 else None, None, url,
                            "Exact delivery PIN matches an officially published locality."))
        if pin in INSTITUTIONS_BY_DELIVERY_PIN:
            name, identity, url = INSTITUTIONS_BY_DELIVERY_PIN[pin]
            if re.search(identity, clean):
                state, district, _ = DELIVERY_PINS[pin]
                matches.append((state, district, name, url, "Delivery PIN and institution match the published campus address."))

    for name, state, district, identity, locality, url, pins in CAMPUS_REFERENCES:
        if re.search(identity, clean) and re.search(locality, city_text):
            matches.append((state, district, name, url, "Delivery address identifies an officially documented campus."))
        elif pin in pins and re.search(r"(?:^" + pin + r"\s*,|\bpin(?: ?code)?\s*[: -]*" + pin + r"\b)", clean):
            matches.append((state, district, None, PIN_REFERENCE_OVERRIDES.get(pin, url),
                            "Delivery PIN matches a PIN published for this locality."))

    abbreviation_states = {
        state for alias, state in STATE_ABBREVIATIONS.items()
        if any(re.fullmatch(r"(?:(?:state|utof):?)?" + re.escape(alias), re.sub(r"[ .]", "", part)) for part in parts)
    }
    if not matches:
        reason = (
            "A state abbreviation needs independent delivery locality evidence."
            if abbreviation_states else "No supported state, district, institution or PIN is explicit in the delivery address."
        )
        return DeliveryGeography("unknown", reason, pin_code=pin)
    states = {match[0] for match in matches}
    if len(states | abbreviation_states) > 1:
        return DeliveryGeography("unknown", "Delivery address contains conflicting geographic indicators.", pin_code=pin)
    state, district, institution, url, reason = max(matches, key=lambda match: (bool(match[2]), bool(match[1])))
    region = TARGET_STATES.get(state)
    return DeliveryGeography("verified" if region else "outside", reason, region, state, district, pin, institution, url)
