"""扩展点常量：契约真相源在代码，版本化随 api_version 演进。"""

DEMO_ECHO = "demo.echo"
DEMO_SLOW = "demo.slow"

# 已定义的同步扩展点
SYNC_EXTENSION_POINTS: frozenset[str] = frozenset({DEMO_ECHO, DEMO_SLOW})

# fail-open 扩展点：插件超时或异常时跳过，不阻断主流程
FAIL_OPEN_EXTENSION_POINTS: frozenset[str] = frozenset({DEMO_ECHO, DEMO_SLOW})
