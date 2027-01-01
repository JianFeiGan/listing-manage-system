from lms_platform.adapters.amazon import AmazonAdapter
from lms_platform.adapters.base import PlatformAdapter
from lms_platform.adapters.ebay import EbayAdapter
from lms_platform.adapters.temu import TemuAdapter
from lms_platform.adapters.tiktok import TikTokShopAdapter

SUPPORTED_PLATFORMS = ("amazon", "ebay", "tiktok_shop", "temu")

_ADAPTERS: dict[str, PlatformAdapter] = {
    "amazon": AmazonAdapter(),
    "ebay": EbayAdapter(),
    "tiktok_shop": TikTokShopAdapter(),
    "temu": TemuAdapter(),
}


def get_adapter(platform: str) -> PlatformAdapter:
    """按平台编码返回适配器实例；未知平台抛 KeyError。"""
    return _ADAPTERS[platform]
