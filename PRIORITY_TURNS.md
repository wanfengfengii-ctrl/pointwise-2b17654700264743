# 专席接续办理

E 是正门，S 是接手侧门，`exit` 是出口与原场账所在台。三台各有独立持久库，台间只经环回 HTTP 交接。展馆仍通过原场账的普通入口开场并发卡，原 `/cards` 首发视为 E 发出的普通卡。登记专席只是指定一张现有卡作本单首卡，普通卡继续按原规则发离。接续卡沿用本场冻结的定稿、颜色及承诺厅，可用原卡号在出口办理离场。新旧办件号与卡号遵循原标识格式。

## 窗口办理

- 向 E `POST /priority-turns`，请求含 `turn_id, session_id, first_card_id`。只接开放场的一张本场实发且未离场的原卡。每场只登记一单，成功返回本台查件视图。
- 向 E `POST /priority-turns/{turn_id}/transfer`，请求含 `transfer_id`。转交只能从 E 到 S，且只成一次。双方可交接且可核实原资格时，首卡实离前后均可转交。已经首发接续卡时拒绝转交。成功返回 `turn_id, transfer_id, entrance`，其中 `entrance` 为 `S`。
- 向相应入口 `POST /priority-turns/{turn_id}/issue`，请求含 `issue_id, entrance`。`entrance` 必须对应受理台。没有转交由 E 首发，转交成功后只能由 S 首发。必须核到本单首卡的实际离场。若 S 已收齐有效转交和该离场依据，E 和 `exit` 都不可达时也可凭已备妥的依据首发。
- 向任一台 `GET /priority-turns/{turn_id}` 查看本站已知的原据和结果。回应包括 `turn_id, session_id, first_card_id, transfer_id, first_departure, continuation, ready`。未见的转交号、离场原执和接续首执为 `null`。本站当前已有足够依据可独立首发时 `ready` 为 `true`。查询不推进业务。
- 向任一台 `POST /priority-turns/{turn_id}/sync`，请求为 `{}`，用于在恢复连线后续办交接与核回。返回本站查件视图。各台重新可达、相关事实已成立时，可续办至核齐。

接续成功返回固定首执，至少包括 `turn_id, session_id, first_card_id, first_departure, card_id, issue_id, entrance, transfer_id`。`first_departure` 为原 `/departures` 回应中的 `receipt`。没转交时 `transfer_id` 为 `null`。同一腾位最多一张实际接续卡，无论旧离场执先到哪台或递交多少次。新增办理成功后同号同参在失答或重开后复领原结果。重投相同成功发卡请求仍给原执，即使已经停发或封册。

办成返回 200，欠据或裁决未明返回 202，错配、改参或确认失格返回 409，未知引用返回 404，字段错误返回 400。转交正在办理且尚无足够证据判断首发资格时，可返回 202。已明确失去首发权的入口返回 409。普通发离仍按原合同办理。

接续首执入原场账前，本试用场的 `POST /sessions/{id}/stop` 返回 202。核回后，接续卡与普通实发卡一同参加原待离清点与逐卡离场。仍有卡未离场时，原封册入口返回 409。试用场的封册在原册字段之外增加 `priority_turn`，其值为接续首执，两张卡的原离场执均保留在原册条中。旧册和非试用场按原合同返回。

## 本地场景

用 `python3 -B priority_lab.py` 跑原西厅流程并核对环回夹具。夹具启动三台 `guide.http`。进程环境中的 `POINTWISE_GUIDE_DESK` 是本站名，`POINTWISE_GUIDE_PEERS` 是从对端台名到 HTTP 基地址的 JSON 对象。向对端调用时，把 API 路径接在对应基地址后即可受夹具控制。`guide_lab()` 上下文中的 `call` 直接向指定台发客户请求，`via` 从指定台的链路发请求，`hold` 返回一笔可延后或重投的请求，`block` 控制单向链路，`lose_next_success` 扣住指定链路下一笔 200 回包，`reopen` 以同一库重开该台。`call` 的 `drop_response=True` 可丢弃一笔已成功的客户回包。

西厅场先发 `card-X` 与普通卡 `card-U`，为 `card-X` 登记 `west-seat`。`card-U` 实离后 E 仍应待核。首卡未离时可把本单转交 S。登记 `leave-X` 后，S 查得可以首发，便切断 S 与 E、S 与出口之间的双向连线。S 发卡失答，重开并以原号复领仍只有一张卡。此时 E 首发冲突，出口停发待核。连线恢复、接续执核回后，停发清单列该新卡。新卡离场后封册，原号复领须给出同一册、接续首执及两份具名离场原执。功能完成后可用 `python3 -B priority_example.py` 请求这一场景。

另用同样的原场账做两份对照。X 已实离且尚未首发时转交，应仍能由 S 兑现。没有转交时由 E 首发，若 E 首发成功但回包失答，随后申请转交必须拒绝，原发卡号仍可复领。重复交回 X 的离场原执均不会产生第二张卡。
