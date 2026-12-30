title: 网络丢包处理手册
version: 2
active: true
services: *

## 现象识别
丢包率与网络往返时延同时升高，日志出现 connect reset by peer，通常与链路拥塞或设备端口异常有关。

## 排查步骤
分段测试链路，定位丢包发生的网络段，核对设备端口错误计数与带宽占用。
