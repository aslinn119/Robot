# 玩家回答与改口接口

适用：player_hides（玩家藏牌、机器人猜牌）。robot_hides 的提问、揭牌、最终猜测、退出确认保持原流程。

## 正常回答
A 在当前 speech.listen 窗口返回原有十字段，intent=answer，answer=true/false，绑定字段原样回传。C 立即记入当前题、扣一次提问次数，并向 D 发出下一步策略请求；不再进入 waiting_answer_confirm。重复投递原事件不会再次记账。unsupported/ambiguous 不记账，重新提示回答。

## 显式改口：A 需要配合
C 在可修改窗口的 allowed_intents 中加入 correct_answer，并在 speech.listen.payload 中增加 correction_question_id：最近一条已提交回答的 question_id；不可修改时为 null。A 可以忽略新增元数据，普通回答兼容现有客户端。

A 识别“上一题我答错了，应该是/不是”等明确指向上一答的改口时，返回 intent=correct_answer、answer=最终明确的布尔值，并在原十字段之外增加 correction_question_id，原样复制窗口该字段。pending_id/pending_version/question_id 仍原样复制当前窗口，不能替换成上一题。comparison/number/reason 为 null，其他字段沿用原协议。普通 answer 回执不要添加第十一字段。

同一收音文本中“是，啊不对，不是”应由 A 归一为 answer=false，C 对当前题只提交一次；“不是……不对，是”归一为 answer=true。出现互相矛盾且不能判断最后结论、没有明确结论的改口时回 unsupported，reason=ambiguous。C 不二次猜测原始文本。A 尚未新增该意图前，仅普通直接回答可用，不能宣称语音改口已经联调通过。

机器人下一题问完后，单独的“不是”一律作为当前题 answer=false；只有明确指向上一答才发 correct_answer。A 不得把普通否定自动归为改口。

## 更正边界
仅能更正最近一条已经提交的回答。在下一题回答提交前、最终猜测确认锁定前的有效收音窗口内允许更正；下一题一旦提交，旧题不可改。最终猜测提出但尚未确认时仍可改，C 撤回该猜测并重新推理。暂停、退出确认、揭牌阶段及最终猜测锁定后不允许更正。不支持在播报期间打断，也不承诺后台录音。

更正不扣次数、不增加 history 行数；私有日志记录原答案、新答案、题号和时间。C 增加 input_epoch，作废未回答的下一题或待确认猜测；排队任务取消，执行中任务仅请求取消，绝不伪造终态。旧 epoch 的迟到回执不得推进流程。提示更正完成后，D 收到修正后的完整 history，重新计算候选和下一步。D 无需增加接口字段，也不得沿用缓存中的旧答案。

## 例子
第一问“大于5”答“是” -> history=[true]，剩6次。
下一问期间明确说“上一题应该不是” -> history=[false]，仍剩6次，重新出题。
下一问仅答“不是” -> history=[true,false]，剩5次。

## 部署与验收
Python 服务需要重启才加载代码。更新文件不代表当前进程已切换；在当前对局结束、模块任务空闲后协调重启。语音改口需要 A 按上述意图升级后共同实测；C 软件回归不能代替实机收音验收。
