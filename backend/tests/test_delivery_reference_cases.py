import pytest

from critical_app.delivery_geography import classify_delivery


@pytest.mark.parametrize(("address", "state", "district", "pin", "institution"), [
    ("221005,Institute of Medical Sciences Banaras Hindu University",
     "Uttar Pradesh", "Varanasi", "221005", "Institute of Medical Sciences, Banaras Hindu University"),
    ("IMS, BHU, PIN Code221 005",
     "Uttar Pradesh", "Varanasi", "221005", "Institute of Medical Sciences, Banaras Hindu University"),
    ("584101,District Health and Family Welfare Office, Ek Minar Road, Raichur",
     "Karnataka", "Raichur", "584101", None),
    ("492001,Jail Road, Pt. J.N.M Medical College, Raipur",
     "Chhattisgarh", "Raipur", "492001", None),
    ("181134,All India Institute Of Medical Science, Vijaypur, Jammu, 181134",
     "Jammu and Kashmir", "Samba", "181134", "AIIMS Jammu"),
    ("181141,BMO Office , Community Health Centre Ramgarh",
     "Jammu and Kashmir", "Samba", "181141", "Community Health Centre Ramgarh"),
    ("190011,Skims Soura",
     "Jammu and Kashmir", "Srinagar", "190011", "Sher-i-Kashmir Institute of Medical Sciences"),
    ("193103,Government Medical College & Associated Hospital Kantbagh Baramulla",
     "Jammu and Kashmir", "Baramulla", "193103", "Government Medical College and Associated Hospital Baramulla"),
    ("***********Baramulla", "Jammu and Kashmir", "Baramulla", None, None),
    ("***********Kamrup", "Assam", None, None, None),
    ("Department of Trauma & Emergency AIIMS Raipur", "Chhattisgarh", "Raipur", None, "AIIMS Raipur"),
    ("Department of Pulmonary Medicine at AIIMS Raipur", "Chhattisgarh", "Raipur", None, "AIIMS Raipur"),
    ("221005, Central Store", "Uttar Pradesh", "Varanasi", "221005", None),
    ("181134, Drug Store", "Jammu and Kashmir", "Samba", "181134", None),
    ("700104,ESIC HOSPITAL JOKA, DIAMOND HARBOUR ROAD",
     "West Bengal", "South 24 Parganas", "700104", "ESIC Medical College and Hospital Joka"),
    ("700104, Central Store", "West Bengal", "South 24 Parganas", "700104", None),
])
def test_named_delivery_or_exact_pin(address, state, district, pin, institution):
    result = classify_delivery(address)
    assert (result.state, result.district, result.pin_code, result.institution) == (state, district, pin, institution)
    assert result.status == ("verified" if state == "Jammu and Kashmir" else "outside")
    assert result.reference_url.startswith("https://")


@pytest.mark.parametrize(("address", "state"), [
    ("700043,11, Garden Reach Road, SE Railway, Kolkata", "West Bengal"),
    ("803213,GSTIN: 10AAACN0255D2ZC NTPC Stores Barh Super Thermal Power Project P.O. BARH PATNA 803213", "Bihar"),
    ("835210,AT-NEW COLLECTORATE BUILDING GROUND FLOOR, ROOM NO. 1 CHAIBASA ROAD, KHUNTI", "Jharkhand"),
    ("380005,MM DEPARTMENT, WESTERN SECTOR COLONY, BEHIND ONGC DISPENSERY, ONGC CHANDKHEDA", "Gujarat"),
    ("695012,HLL LIFECARE LTD, HLL BHAVAN, POOJAPURA, THIRUVANANTHAPURAM", "Kerala"),
    ("683556,HLL Lifecare Ltd, Irapuram Factory, Plot No. 1 & 2, Rubber Park", "Kerala"),
    ("451551,Civil Surgeon Store T.B.Compound Barwani", "Madhya Pradesh"),
    ("110095,Guru Teg Bahadur Hospital, Dilshad Garden", "Delhi"),
    ("206122,AUTONOMOUS STATE MEDICAL COLLEGE AURAIYA", "Uttar Pradesh"),
    ("208002,Swaroop Nagar, Kanpur", "Uttar Pradesh"),
    ("GMERS  GENERAL HOSPITAL,VADNAGAR, SIPOR ROAD,KHARVAD MEDAN, VADNAGAR-384355", "Gujarat"),
    ("226002,Kalyan Singh Super Specialty Cancer Institute CG City Sultanpur Road Lucknow", "Uttar Pradesh"),
    ("273013,ICMR- REGIONAL MEDICAL RESEARCH CENTRE, GORAKHPUR, B R D MEDICAL COLLAGE CAMPUS, NEAR SBI, GORAKHPUR", "Uttar Pradesh"),
    ("361110,Dr.Shyamaprasad Mukharji Urban community Health Center,Hapa Marketing Yard Road,Near Mohannagar Aavas Hapa-dist.Jamnagar", "Gujarat"),
    ("744104,Central Medical Store, Directorate of Health Services Andaman & Nicobar Administration", "Andaman and Nicobar Islands"),
    ("334004,DIVISIONAL RAILWAY HOSPITAL, NEAR BABU LAL PHATAK, LALGARH BIKANER", "Rajasthan"),
    ("302006,ESIC Model hospital, Laxminagar, Ajmer road, Jaipur", "Rajasthan"),
    ("713209,M G AVENUE DURGAPUR , WB-713209", "West Bengal"),
    ("395010,Near Sahara Darwaja, Opposite to Bombay Market, Umarwada, Surat", "Gujarat"),
    ("560064,OFFICE OF THE PCMO,RAILWAY HOSPITAL.,RAIL WHEEL FACTORY, YELAHANKA, BENGALURU - 560064", "Karnataka"),
    ("700054,54 BAGMARI ROAD,KOL-700054", "West Bengal"),
    ("732141,29 BN BSF, ARADHPUR MALDA", "West Bengal"),
    ("497229,CMHO MAIN ROAD SURAJPUR", "Chhattisgarh"),
    ("400085,Material Receipt Cell (MRC), North Gate, Central Stores Unit, BARC, TROMBAY, MUMBAI", "Maharashtra"),
    ("387001,General Hospital Behind Kidney Hospital, Petlad Road, Nadiad", "Gujarat"),
    ("620014,MATERIALS MANAGEMENT, IV FLOOR, BUILDING -24, HIGH PRESSURE BOILER PLANT, BHARAT HEAVY ELECTRICALS LIMITED, TIRUCHIRAPPALLI 14", "Tamil Nadu"),
    ("362560,Sub District Hospital, Una", "Gujarat"),
    ("381012,GMERS MEDICAL COLLEGE GANDHINAGAR OPP.PATHIKASHRAM, CIVIL HOSPITAL CAMPUS, SECTOR- 12, GANDHINAGAR", "Gujarat"),
    ("209101,AUTONOMOUS STATE MEDICAL COLLEGE KANPUR DEHAT", "Uttar Pradesh"),
    ("231219,Obra Thermal Power Plant", "Uttar Pradesh"),
    ("387002,KHEDA DISTRICT PANCHAYAT Opp. GEB, Near Collector office, Dabhan road, NADIAD", "Gujarat"),
    ("400093,ESIC Medical College and Hospital, central Road ,near Marol Bus Depot, Andheri East, Mumbai - 400093.", "Maharashtra"),
    ("425201,OFFICE OF SR DMO BSL, DIVISIONAL RAILWAY HOSPITAL, BHUSAWAL", "Maharashtra"),
    ("440001,DRM OFFICE CENTRAL RAILWAY KINGSWAY NAGPUR", "Maharashtra"),
    ("573116,Administative Medical Officer, Taluk General Hospital,Channarayapatna,Hass an Dist-573116 Salagame Road Hassan.", "Karnataka"),
    ("641105,58,kamarajar road ,varadharajapuram singanallur ,coimbatore", "Tamil Nadu"),
    ("815301,DC Office Giridih", "Jharkhand"),
    ("848101,O/o- Chief Medical Superintendent, Railway Hospital, East Central Railway, Samastipur-848101", "Bihar"),
])
def test_observed_outside_delivery_has_an_official_reference(address, state):
    geography = classify_delivery(address)
    assert (geography.status, geography.state) == ("outside", state)
    assert geography.reference_url.startswith("https://")


@pytest.mark.parametrize(("address", "district", "institution"), [
    ("RH Solan", "Solan", "Regional Hospital Solan"),
    ("CH Dehra", "Kangra", "Civil Hospital Dehra"),
    ("CH Poanta", "Sirmaur", "Civil Hospital Paonta Sahib"),
    ("CH Manali", "Kullu", "Civil Hospital Manali"),
    ("Dr.RKGMC Hamirpur", "Hamirpur", "Dr. Radhakrishnan Government Medical College Hamirpur"),
    ("RH Reckong Peo", "Kinnaur", "Regional Hospital Reckong Peo"),
    ("CH Rohru", "Shimla", "Civil Hospital Rohru"),
    ("CH Tegubehar", "Kullu", "Civil Hospital Tegubehar"),
])
def test_documented_himachal_government_hospitals_verify_delivery(address, district, institution):
    result = classify_delivery(address)
    assert (result.status, result.region_key, result.state, result.district, result.institution) == (
        "verified", "himachal-pradesh", "Himachal Pradesh", district, institution,
    )
    assert result.reference_url.startswith("https://")


@pytest.mark.parametrize("address", [
    "Receiving Store", "Quan", "Q", "Qua", "i.e. Trauma & Emergency", "Store, Raipur", "IMS, BHU",
    "Warehouse, stock number R221005B", "Warehouse, stock number RA584101",
    "Warehouse, PIN 584199", "Institute of Medical Sciences Banaras Hindu University, Punjab, 221005",
    "181134, All India Institute Of Medical Science, Vijaypur, Karnataka",
    "Community Health Centre Ramgarh", "Road to Baramulla", "Kantbagh Road",
    "221005, Pharmacy, 190018",
    "381012, Central Medical Store",
    "Sub District Hospital, Una",
    "Local Office, Hamirpur",
    "700104, ESIC Hospital Joka, Punjab",
])
def test_unsupported_or_conflicting_delivery_stays_unknown(address):
    result = classify_delivery(address, office="AIIMS Vijaypur, Jammu 181134")
    assert result.status == "unknown"
    assert result.institution is None
    assert result.region_key is None
