# 真库验收的历史陷阱

## 1. 事务快照导致"写完读不到"

pymysql 默认 REPEATABLE READ：同一连接第一次 SELECT 建立的快照，**看不到其他连接之后提交的数据**。用读连接校验 HTTP 写入时会误判"没写进去"。

- 现象：脚本先 SELECT 基线 → HTTP 写 → 再 SELECT 仍为空。
- 解决：读连接设 `autocommit=True`，或每次查询前 `commit()/rollback()` 重新开事务。

## 2. settings.lastPeriodStart 不回退

`clearPeriodStart` 只清 records 标记，`settings.lastPeriodStart` 仍保留旧值（服务端只在新增更晚开始时更新）。页面按 records 判断状态，但预测/提醒可能受影响——记录为观察项。

## 3. JSON 列与默认值

- 某些 NOT NULL 列没有默认值（如 `isPeriod`），手写 INSERT 必须显式给值，否则 `Field doesn't have a default value`。
- JSON 列读回是字符串，需 `json.loads`；写库用 `json.dumps(..., ensure_ascii=False)`。
- 假游标要返回 `tuple`（真实 PyMySQL 行为），用 list 会掩盖类型问题。

## 4. 端口与实例混淆

- XAMPP 常占用 3306；项目实例需要 `mysqld --defaults-file=... --port=3307` 单独起。
- 服务端 8099 与 MySQL 3307 是两回事，`/health` 的 `mysql:true` 才说明 DB 通。

## 5. ACL / 临时目录

- `%TEMP%\pytest-of-86155` 可能被旧账号锁住，导致 pytest tmp_path 报 WinError 5。用管理员删除，不要改 pytest 配置绕过。

## 6. 测试数据残留

- 测试号六表都要清；只清 records 会留下 settings/quota 影响后续用例。
- 清完再核对真实用户行数与关键字段。
