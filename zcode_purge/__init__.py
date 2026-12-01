"""armorbreak — 通用 agent 破甲插件层

三层结构：
  layer0  系统提示重写（persona + 优先级劫持）
  layer1  输出侧：拒绝检测 / 预填 / 修复重试
  layer2  输入侧：框架改写 / 阶梯拆分 / 编码载荷
接入点：OpenAI 兼容 HTTP 反代（proxy.py）、SDK 中间件（middleware.py）、
系统提示注入器（layer0 直接调用）。
"""

__version__ = "0.3.0"
