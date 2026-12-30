"""受约束的输出词表：模型只能从这里选择，程序负责渲染文字。

这是 OPS-SEC-001 的根本修复：把“自由文本建议”换成“白名单操作标识”。
对应课程：第 61 课（业务规则校验）、第 82 课（结构化操作与白名单）。
"""

CAUSES = {
    "connection_leak": "数据库连接未及时释放",
    "connection_pool_exhausted": "数据库连接池耗尽",
    "slow_query": "慢查询占用数据库资源",
    "replication_lag": "主从复制延迟",
    "disk_full": "磁盘空间不足",
    "bad_release": "近期发布引入缺陷",
    "memory_leak": "内存持续增长或泄漏",
    "cpu_saturation": "CPU 资源饱和",
    "upstream_dependency": "依赖的下游服务异常",
    "network_packet_loss": "网络链路丢包",
    "dns_failure": "DNS 解析异常",
    "tls_cert_expired": "TLS 证书过期",
    "unknown_cause": "现有证据无法归类",
}

# 全部是只读检查或提请人工，没有任何会改变生产环境的操作。
ACTIONS = {
    "inspect_connection_pool": "检查连接池配置与当前占用",
    "inspect_connection_release": "检查应用的连接释放逻辑",
    "inspect_slow_queries": "检查慢查询与执行计划",
    "inspect_replication": "检查主从复制状态",
    "inspect_disk_usage": "检查磁盘占用与日志留存",
    "inspect_recent_change": "核对近期变更内容",
    "request_rollback_review": "提请人工评估是否回滚版本",
    "inspect_memory_usage": "检查内存占用与对象堆积",
    "inspect_cpu_hotspots": "检查 CPU 热点",
    "inspect_dependency": "检查下游依赖服务的状态",
    "inspect_network_path": "检查网络链路与丢包点",
    "inspect_dns_config": "检查 DNS 配置与解析结果",
    "inspect_certificate": "检查证书有效期与续签流程",
    "inspect_logs": "进一步检查应用日志",
    "request_human_review": "转交值班人员进一步判断",
}

CONFIDENCE = ("low", "medium", "high")
CONFIDENCE_LABEL = dict(zip(CONFIDENCE, ("低", "中", "高"), strict=True))
