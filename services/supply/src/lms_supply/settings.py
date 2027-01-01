from lms_shared.config import BaseServiceSettings


class SupplySettings(BaseServiceSettings):
    """supply 服务配置：在公共配置上增加 product 服务地址。"""

    product_url: str = "http://localhost:8002"
