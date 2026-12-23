# -*- coding: utf-8 -*-
"""PowerTimer 分层实现。

之所以拆成独立包，是为了让配置、调度与 Win32 调用不依赖 pywebview，
既能在 SYSTEM/后台上下文中复用，也便于做无界面的编译与逻辑校验。
"""
