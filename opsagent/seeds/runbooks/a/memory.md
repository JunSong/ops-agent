title: 内存异常处理手册
version: 2
active: true
services: *

## 现象识别
内存使用率持续上升、实例反复重启、日志出现 OutOfMemoryError，说明内存无法被及时回收。

## 排查步骤
对比重启前后的内存曲线，导出堆快照检查对象堆积，核对缓存是否设置容量上限。
