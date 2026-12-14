"""Implemented official source listing adapters."""

from .aiims_jammu import ADAPTER as AIIMS_JAMMU_ADAPTER
from .bilaspur import BilaspurAdapter
from .chamba import ADAPTER as CHAMBA_ADAPTER
from .esic_and_state import ESIC_AND_STATE_ADAPTERS
from .gem import GeMAdapter
from .gem_global import GeMGlobalAdapter
from .hll import ADAPTER as HLL_ADAPTER
from .institutional import IGMC_ADAPTER, UHSR_ADAPTER
from .jkmscl import JKMSCLAdapter
from .js_portals import JS_PORTAL_ADAPTERS
from .kcgmc import KCGMCAdapter
from .national_and_regional_new import NEW_HEALTHCARE_ADAPTERS
from .nic_portal import nic_adapters
from .punjab_institutions import ICMR_ADAPTER, NHM_ADAPTER, PATIALA_ADAPTER
from .regional_institutions import REGIONAL_ADAPTERS
from .rishikesh import RishikeshAdapter
from .shkm import ADAPTER as SHKM_ADAPTER
from .skims import ADAPTER as SKIMS_ADAPTER
from .types import FetchedPage, FetchError, PageSpec, PersistedPage, SourceAdapter
from .unlocked_institutions import UNLOCKED_ADAPTERS
from .uttarakhand_and_hp import UTTARAKHAND_HP_ADAPTERS
from .waf_portals import WAF_PORTAL_ADAPTERS

ADAPTERS: dict[str, SourceAdapter] = {
    "aiims-bilaspur": BilaspurAdapter(),
    AIIMS_JAMMU_ADAPTER.source: AIIMS_JAMMU_ADAPTER,
    "aiims-rishikesh": RishikeshAdapter(),
    CHAMBA_ADAPTER.source: CHAMBA_ADAPTER,
    "gem": GeMAdapter(),
    "gem-global": GeMGlobalAdapter(),
    HLL_ADAPTER.source: HLL_ADAPTER,
    ICMR_ADAPTER.source: ICMR_ADAPTER,
    IGMC_ADAPTER.source: IGMC_ADAPTER,
    "jkmscl": JKMSCLAdapter(),
    "kcgmc-karnal": KCGMCAdapter(),
    NHM_ADAPTER.source: NHM_ADAPTER,
    PATIALA_ADAPTER.source: PATIALA_ADAPTER,
    SHKM_ADAPTER.source: SHKM_ADAPTER,
    SKIMS_ADAPTER.source: SKIMS_ADAPTER,
    UHSR_ADAPTER.source: UHSR_ADAPTER,
    **REGIONAL_ADAPTERS,
    **UNLOCKED_ADAPTERS,
    **ESIC_AND_STATE_ADAPTERS,
    **JS_PORTAL_ADAPTERS,
    **WAF_PORTAL_ADAPTERS,
    **UTTARAKHAND_HP_ADAPTERS,
    **NEW_HEALTHCARE_ADAPTERS,
    **nic_adapters(),
}

__all__ = ["ADAPTERS", "FetchError", "FetchedPage", "PageSpec", "PersistedPage"]
