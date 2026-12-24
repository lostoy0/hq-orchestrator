# 第 0–3 波反例 → 回归用例对照表

三方评审定稿（`.hq/retro/2026-12-15-cross-review.md`，在主检出里，被 git 忽略）第三节每个条目的反例，各由哪个回归用例看守。第 3 波 E4 建立，`tests/test_regression_map.py` 核对表里每个用例都真实存在：Python 写成 `文件::类::方法`，shell 写成 `文件::断言标签里一段只出现一次的原文`。不是评测框架，也不进额外的 CI 步骤：跟着普通单元测试一起跑。

- 条目列：第 0 波包 A–F 照定稿编号；`S1`–`S6` 是第 1 波；`C1(W2)`–`C3(W2)` 是第 2 波（和第 0 波包 C 区分）；`E1(W3)`–`E5(W3)` 是第 3 波（和第 0 波包 E 区分）。
- 依赖环境的用例：`E6` 走查和 `C2(W2)` 截图要 Playwright（没装就跳过；合入 main 和发版前在本机设 `HQ_REQUIRE_PLAYWRIGHT=1` 真跑，见 CONTRIBUTING.md）；`D3` 逗号小数用例在没装对应区域设置的机器上记为跳过。
- `S3`、`S5`、`C2(W2)`、`C3(W2)`、`E2(W3)` 的多数行是文档接线的静态检查，只能证明文字在，不能证明行为；行为靠改 `SKILL.md` 时同宿主同模型的改前改后抽样（各波实施汇报第四节）。
- “汇报已声明不做”的行是各波实施汇报里明说没做或留给后续的部分，不是漏测。

| 条目 | 子反例（一句） | 用例 |
|---|---|---|
| A1 | `**/LEDGER.md` 这类 `**/` 开头的独占写界永不匹配（`a/LEDGER.md` 照样能锁、审计放过） | `tests/test_federated_locks_paths.py::PathFormsTest::test_leading_globstar_hq_exclusive_and_convergent_entries_protect` |
| A1 | `**/package-lock.json` 收敛保护失效（匹配与重叠判断） | `tests/test_federated_locks_glob.py::GlobCrossCheckTest::test_reviewed_counterexamples` |
| A1 | 会话写界 `**/*.md` 撞上默认独占文件（BOARD.md、.hq/LEDGER.md）不被拒 | `tests/test_federated_locks_paths.py::PathFormsTest::test_leading_globstar_scope_is_checked_against_hq_exclusive_files` |
| A1 | 连续 `**`、`dir/**/` 形状的写界不匹配、不判重叠 | `tests/test_federated_locks_paths.py::PathFormsTest::test_double_globstar_and_globstar_dir_scopes` |
| A1 | 随机对拍：匹配结果与独立参照实现不一致 | `tests/test_federated_locks_glob.py::GlobCrossCheckTest::test_matches_file_agrees_with_reference` |
| A1 | 随机对拍：该重叠却报不重叠 | `tests/test_federated_locks_glob.py::GlobCrossCheckTest::test_overlap_agrees_with_reference` |
| A2 | `apps/api` 与 `apps/api/users.py`、`apps/api/*.ts` 能同时上锁 | `tests/test_federated_locks_paths.py::PathFormsTest::test_bare_directory_means_the_file_or_everything_under_it` |
| A2 | `--convergent migrations`、`--hq-exclusive .hq` 形同虚设 | `tests/test_federated_locks_paths.py::PathFormsTest::test_bare_directory_in_convergent_and_hq_exclusive_lists` |
| A3 | `[slug]`/`[id]` 被当通配（`[id]` 匹配 `i`、`d`） | `tests/test_federated_locks_paths.py::PathFormsTest::test_bracket_route_paths_are_literal` |
| A3 | 大小写不同的同一文件不算重叠（按卷处理） | `tests/test_federated_locks_paths.py::PathFormsTest::test_case_follows_the_volume` |
| A3 | `packages/./billing/`、`//` 不算重叠 | `tests/test_federated_locks_paths.py::PathFormsTest::test_dot_segments_and_repeated_slashes_are_the_same_path` |
| A3 | 抄错的字段（全角逗号、反引号、`\\|` 尾巴等）照单全收 | `tests/test_federated_locks_paths.py::PathFormsTest::test_card_copy_leftovers_are_rejected` |
| A3 | git 给出的文件名被裁空白、改写 | `tests/test_federated_locks_paths.py::PathFormsTest::test_git_file_names_are_not_trimmed_or_rewritten` |
| A4 | 改名只看新名，旧路径越界看不见 | `tests/test_federated_locks_audit.py::AuditFinalCommitTest::test_rename_into_scope_also_reports_the_old_path` |
| A4 | 把 HQ 独占文件改名进写界不报 | `tests/test_federated_locks_audit.py::AuditFinalCommitTest::test_renaming_hq_exclusive_file_into_scope_is_a_violation` |
| A4 | 默认配置下中文文件名被 git 转义后报越界 | `tests/test_federated_locks_audit.py::AuditFinalCommitTest::test_non_ascii_file_name_inside_scope_passes` |
| A4 | 按提示词 rebase 后用派发旧基线，把别人的提交算进来 | `tests/test_federated_locks_audit.py::AuditFinalCommitTest::test_rebased_candidate_is_audited_from_merge_base_with_target` |
| A4 | 分支模式审到 0 个文件也通过 | `tests/test_federated_locks_audit.py::AuditFinalCommitTest::test_branch_mode_base_to_head_with_zero_files_fails` |
| A4 | 已暂存未提交的越界文件看不见 | `tests/test_federated_locks_audit.py::AuditFinalCommitTest::test_staged_out_of_scope_file_is_listed_and_fails` |
| A4 | 直推不在推送前终检、目标变了不重验、PARTIAL 也直推 | `tests/test_federated_locks.py::FederatedLocksTest::test_render_prompt_direct_push_checks_before_push_and_partial_goes_to_task_branch` |
| A5 | 锁表“读-校验-写”无文件锁，并发丢锁 | `tests/test_federated_locks_table.py::LockTableTest::test_parallel_disjoint_locks_all_land` |
| A5 | 两个重叠的 lock 并发同时成功 | `tests/test_federated_locks_table.py::LockTableTest::test_parallel_overlapping_locks_only_one_wins` |
| A5 | 预留转活跃丢收敛文件 | `tests/test_federated_locks_table.py::LockTableTest::test_conversion_keeps_reserved_convergent_files_and_scope` |
| A5 | 锁表路径写错时静默新建空表 | `tests/test_federated_locks_table.py::LockTableTest::test_only_init_creates_the_table` |
| A5 | 锁表内容类型不对被当空表覆盖 | `tests/test_federated_locks_table.py::LockTableTest::test_malformed_table_is_left_untouched` |
| A5 | 生成提示词时计划独占清单顶掉锁表里的 | `tests/test_federated_locks_table.py::LockTableTest::test_plan_exclusive_list_is_merged_not_replaced` |
| A5 | 交接文件不在默认保护范围 | `tests/test_federated_locks_table.py::LockTableTest::test_handoff_file_is_hq_exclusive` |
| A6 | 不传审查结论时同步卡片默认写“审查通过/已清理/DONE” | `tests/test_federated_locks.py::FederatedLocksTest::test_render_report_sync_defaults_are_not_provided` |
| A6 | PARTIAL 不带审查结论时仍写默认值 | `tests/test_federated_locks.py::FederatedLocksTest::test_render_report_partial_without_review_is_not_provided` |
| A6 | 互相冲突的字段照常出卡 | `tests/test_federated_locks.py::FederatedLocksTest::test_render_report_rejects_conflicting_fields` |
| A6 | 释放卡远程状态缺省写成已完成 | `tests/test_federated_locks.py::FederatedLocksTest::test_render_report_release_remote_status_default_is_not_provided` |
| A7 | NaN/无穷大抛堆栈、退出码与“有冲突”同为 1 | `tests/test_federated_locks_table.py::LockTableTest::test_non_finite_numbers_exit_2` |
| A7 | 计划 JSON 类型错误抛堆栈 | `tests/test_federated_locks_table.py::LockTableTest::test_wrong_json_types_in_plan_exit_2` |
| A7 | 意外异常退出码与“有冲突”相同 | `tests/test_federated_locks_table.py::LockTableTest::test_unexpected_internal_error_is_not_exit_1` |
| A7 | 找不到锁时不说是仅预留、已过期还是已释放 | `tests/test_federated_locks_table.py::LockTableTest::test_lock_not_found_says_reserved_expired_released_or_unknown` |
| B1 | 跨行列出的 BLOCKERS 仍判已交付 | `tests/test_scale.py::DeliveryBlockersB1::test_blockers_listed_on_the_following_lines` |
| B1 | 完成文件（done file）里的 blockers 被忽略 | `tests/test_scale.py::DeliveryBlockersB1::test_done_file_blockers` |
| B1 | 四反引号围栏里的示例交付块被当真 | `tests/test_scale.py::DeliveryStrictnessB1::test_example_inside_a_longer_fence_is_not_a_section` |
| B1 | `STATUS: DONE / PARTIAL` 判已交付 | `tests/test_scale.py::DeliveryStrictnessB1::test_status_must_be_exactly_done` |
| B1 | `VERIFY: 未运行测试` 判已交付 | `tests/test_scale.py::DeliveryStrictnessB1::test_verify_that_only_says_not_run_is_no_result` |
| B1 | `VERIFY: pytest 1 failed` 判可归并（按汇报改为“已收到、mergeable=unverified”） | `tests/test_scale.py::DeliveryReceivedVsMergeableB1::test_a_complete_claim_is_received_and_still_unverified` |
| B1 | 文本与完成文件两套解析结论不同 | `tests/test_scale.py::DeliveryStrictnessB1::test_done_file_follows_the_same_rules` |
| B2 | 已交付分片仍被建议再拆并占掉空槽 | `tests/test_scale_b2_b4_b5.py::ReturnedShardsAreNotRunningB2::test_delivered_shard_is_skipped_and_leaves_the_slots` |
| B2 | 零进度分片跑 300 分钟仍返回“不用处理” | `tests/test_scale_b2_b4_b5.py::StalledShardsAreReportedB2::test_no_progress_far_past_the_estimate_is_reported` |
| B2 | 进度 1%–5% 被误判掉队 | `tests/test_scale_b2_b4_b5.py::MinimumSampleB2::test_one_to_five_percent_is_too_early_to_judge` |
| B2 | JSONL 里的进度行读不出来 | `tests/test_scale_b2_b4_b5.py::ProgressFromEventLogsB2::test_jsonl_of_progress_records_and_mixed_logs` |
| B2 | 空槽不按能省的时间分配 | `tests/test_scale_b2_b4_b5.py::SlotsGoWhereTheyHelpMostB2::test_slots_go_to_the_shard_that_saves_most_in_any_input_order` |
| B2 | 再拆前不确认旧分片已缩范围或停写 | `tests/test_scale_b2_b4_b5.py::ResplitWaitsForTheOriginalB2::test_resplit_says_to_wait_for_the_original` |
| B2 | 收不到消息的通道（W）分片照常建议再拆 | `tests/test_scale_b2_b4_b5.py::ResplitWaitsForTheOriginalB2::test_a_shard_that_cannot_be_messaged_is_reported` |
| B2 | W 通道没回信时等部分交付或改用静态分片 | **汇报已声明不做** |
| B3 | 按路径归因后直接给“其余可合入” | `tests/test_scale.py::LocateOrderNotVerdictB3::test_path_hit_is_where_to_look_first_not_a_verdict` |
| B3 | 照着输出走会把真正的故障片合进去 | `tests/test_scale.py::LocateOrderNotVerdictB3::test_following_next_never_keeps_the_broken_shard` |
| B3 | 保留组不要求重跑失败用例 | `tests/test_scale.py::LocateOrderNotVerdictB3::test_kept_group_must_rerun_the_failures` |
| B3 | 失败列表为空时输出“全部照常合入” | `tests/test_scale.py::LocateOrderNotVerdictB3::test_empty_failures_means_every_shard_is_a_suspect` |
| B4 | 归属表写成 `shared/**` 被静默忽略 | `tests/test_scale_b2_b4_b5.py::MergeGroupPathsB4::test_pattern_owner_key_is_refused` |
| B4 | 不折叠 `..` | `tests/test_scale_b2_b4_b5.py::MergeGroupPathsB4::test_dotdot_is_folded` |
| B4 | 父目录与受保护子文件判断不对称 | `tests/test_scale_b2_b4_b5.py::OwnershipBothWaysB4::test_parent_directory_of_an_owned_file_is_deferred` |
| B4 | 不认识的前置当已满足 | `tests/test_scale_b2_b4_b5.py::DependenciesB4::test_unknown_dependency_is_not_met` |
| B5 | 测试范围漏认 Cargo、Poetry、uv 的锁文件 | `tests/test_scale_b2_b4_b5.py::LockFilesEscalateB5::test_codex_counterexample` |
| B5 | “提高并发上限”的建议重算后并无收益 | `tests/test_scale_b2_b4_b5.py::LimitAdviceOnlyWhenFasterB5::test_codex_counterexample` |
| B5 | 固定开销限片数时仍建议提额（随机对拍） | `tests/test_scale_b2_b4_b5.py::LimitAdviceOnlyWhenFasterB5::test_advice_matches_a_recomputation` |
| C1 | `--check-run` 把旧运行起始版本补成当前安装版本（改写文件） | `tests/test_metrics_record_guard.py::CheckRunReadOnlyTest::test_check_run_leaves_old_runs_byte_identical` |
| C1 | 改动判定随之从“样本不足”翻成“未达到” | `tests/test_metrics_record_guard.py::CheckRunReadOnlyTest::test_changelog_verdict_does_not_flip_after_check_run` |
| C1 | 两个版本字段互相回填、来源不确定也补 | `tests/test_metrics_record_guard.py::FillVersionTest::test_fill_never_overwrites_or_contradicts_a_recorded_version` |
| C1 | 无版本的旧 run 被盖成当前版本而不是标未知单列 | `tests/test_metrics_record_guard.py::CheckRunReadOnlyTest::test_run_without_any_version_is_reported_not_stamped` |
| C1 | 写文件非原子，中断后记录变 0 字节 | `tests/test_metrics_record_guard.py::FillVersionTest::test_failed_write_leaves_the_original_intact` |
| C1 | 起始版本不在运行开始时由脚本写 | `tests/test_metrics_record_guard.py::StartRunTest::test_start_run_records_the_installed_version_once` |
| C2 | 多记（声明 10 实有 16）算零缺行 | `tests/test_metrics_record_guard.py::RecordCountTest::test_extra_lines_are_counted_not_reported_as_zero_missing` |
| C2 | 缺行时覆盖率仍显示 100%、加速比照常显示 | `tests/test_metrics_record_guard.py::RecordCountTest::test_missing_lines_degrade_coverage_and_speedup` |
| C2 | 零覆盖（issues 覆盖 0%）也能判“达到” | `tests/test_metrics_record_guard.py::RecordCountTest::test_value_from_an_unrecorded_field_cannot_be_met` |
| C2 | 不与独立任务清单比编号（改小 run 行数字就能过） | `tests/test_metrics_record_guard.py::RecordCountTest::test_check_run_compares_ids_with_an_independent_list` |
| C2 | 缺行批次的相关比率仍用于校准 | `tests/test_metrics_record_guard.py::RecordCountTest::test_unrelated_criterion_is_not_met_on_a_run_with_missing_lines` |
| C3 | 经过 4 轮冷审的任务仍算“一次通过”（新增首轮无返工率为 0） | `tests/test_metrics_first_round.py::FourRoundTasks::test_first_round_clean_rate_is_zero` |
| C3 | 4 轮冷审的任务触发降档提示 | `tests/test_metrics_first_round.py::FourRoundTasks::test_no_downgrade_hint` |
| C3 | 降档样本不按“用时+尝试+审核+验证”交集算 | `tests/test_metrics_first_round.py::Intersection::test_disjoint_time_and_review_give_no_hint` |
| C4 | 布尔写成字符串放过 | `tests/test_metrics_check_types.py::Types::test_booleans_written_as_strings_or_numbers` |
| C4 | 负数、越界放过 | `tests/test_metrics_check_types.py::Types::test_negative_and_out_of_range` |
| C4 | 无证据的通过放过 | `tests/test_metrics_check_types.py::CrossField::test_pass_without_evidence` |
| C4 | 高风险未审查放过 | `tests/test_metrics_check_types.py::CrossField::test_high_level_task_without_independent_review` |
| C4 | 问题归因指向不存在的任务放过 | `tests/test_metrics_check_types.py::References::test_found_issue_pointing_outside_the_run` |
| C5 | 审中拦住的 major + 用户发现的 minor 被算成漏到用户的 major | `tests/test_metrics_stage_severity.py::MixedStages::test_stage_severity_tells_them_apart` |
| C5 | 归不到来源任务的 major 不计数 | `tests/test_metrics_stage_severity.py::UnattributedMajor::test_counted_with_severity` |
| C5 | 未归因 major 不出信号 | `tests/test_metrics_stage_severity.py::UnattributedMajor::test_signal` |
| C6 | 追加只含变化字段的行，整条旧记录被替换 | `tests/test_metrics_record_guard.py::RecordMergeTest::test_partial_line_does_not_replace_the_full_record` |
| C6 | 同一运行两条 run 行只认最后一条 | `tests/test_metrics_record_guard.py::RecordMergeTest::test_second_run_line_does_not_replace_the_first` |
| C6 | 多目录读取后读覆盖先读，旧副本盖掉更正 | `tests/test_metrics_record_guard.py::RecordMergeTest::test_stale_copy_read_later_does_not_override_the_correction` |
| C6 | 跨项目同名运行互相覆盖 | `tests/test_metrics_record_guard.py::RecordMergeTest::test_same_run_id_in_two_projects_stays_apart` |
| C6 | 冲突记录静默替换/拼接后仍能判“达到” | `tests/test_metrics_record_guard.py::RecordMergeTest::test_quarantined_record_blocks_a_met_verdict` |
| C6 | 更新不走记录命令写完整修订（S4） | `tests/test_record.py::FinishTest::test_refinish_appends_a_complete_revision` |
| C7 | 没写尝试次数的已审任务算“一次未通过”（schema 示例中招） | `tests/test_metrics_caliber.py::AttemptsUnknown::test_schema_example_is_not_a_failed_first_pass` |
| C7 | `--last N` 丢掉没有 run 行的最新批次 | `tests/test_metrics_caliber.py::LastAndVersionFilters::test_last_keeps_the_newest_batch_without_run_line` |
| C7 | 版本筛选悄悄丢批次 | `tests/test_metrics_caliber.py::LastAndVersionFilters::test_version_filter_says_what_it_left_out` |
| C7 | “升档率”不分方向 | `tests/test_metrics_caliber.py::EscalationDirection::test_downgrades_are_not_escalations` |
| C7 | 质量护栏 5 对 5 一次返工就判“未达到” | `tests/test_metrics_caliber.py::QualityGuardOverReviewed::test_one_in_five_is_not_a_proven_drop` |
| C7 | 返工率/护栏分母含未审核任务 | `tests/test_metrics_caliber.py::QualityGuardOverReviewed::test_unreviewed_tasks_do_not_dilute` |
| C7 | 验收表达式路径拼错只显示“样本不足” | `tests/test_metrics_caliber.py::PathTypos::test_misspelled_field_is_unparseable` |
| C7 | 估时只有“偏乐观”信号 | `tests/test_metrics_caliber.py::PessimisticEstimates::test_over_cautious_estimates_signal` |
| C7 | 机器子指标通过就盖掉条目里的人工条件 | `tests/test_metrics_caliber.py::ManualConditions::test_machine_pass_does_not_close_manual_conditions` |
| C8 | 含缓存读取的总量没有字段、只躺在备注里 | `tests/test_metrics_cache_tokens.py::CacheReadTotal::test_separate_totals` |
| C8 | 新字段与 `tokens` 口径混用 | `tests/test_metrics_cache_tokens.py::CacheReadTotal::test_not_mixed_into_tokens` |
| C8 | 字段与备注里的数冲突、坏值 | `tests/test_metrics_cache_tokens.py::CacheReadTotal::test_field_wins_over_notes_and_bad_values_are_ignored` |
| D1 | macOS 交换区占比 >50% 而压力正常时判 RED | `tests/test_resources.sh::darwin: swap 59% with normal pressure is not RED` |
| D1 | 评审机回放（压力级别 2）RED/0 槽：轻任务应 0→1 | `tests/test_resources.sh::darwin replay: light task 0 -> 1 slot` |
| D1 | 只换判据、不放宽内存底线（重任务仍 0 槽） | `tests/test_resources.sh::darwin replay: heavy task stays at 0 slots (memory floor kept)` |
| D1 | 不输出每个限制项和读数可信度 | `tests/test_resources.sh::darwin replay: every limit item listed with level/slots/trust` |
| D1 | 压力严重时交换区再低也应 RED | `tests/test_resources.sh::darwin: critical pressure is RED even with little swap` |
| D2 | Linux cgroup 有限额但读不到用量时按“全部可用”算 | `tests/test_resources.sh::cgroup v2 limit without memory.current: mem_avail unreadable, UNKNOWN, <=1 slot` |
| D2 | cgroup v1 同上（缺 usage_in_bytes） | `tests/test_resources.sh::cgroup v1 limit without usage_in_bytes: mem_avail unreadable` |
| D2 | 没有 cgroup 命名空间时读成宿主机的值（v2） | `tests/test_resources.sh::no cgroup namespace (v2): limits read from own cgroup path` |
| D2 | 没有 cgroup 命名空间时读成宿主机的值（v1 各控制器） | `tests/test_resources.sh::no cgroup namespace (v1): per-controller paths from /proc/self/cgroup` |
| D2 | 容器里负载读的是整台宿主机 | **汇报已声明不做** |
| D3 | 逗号小数区域设置下读不到负载/输出非法 JSON（本机无该区域设置时此断言跳过） | `tests/test_resources.sh::output is valid JSON with load1=2.9` |
| D3 | GREEN 但 0 槽位时不说原因 | `tests/test_resources.sh::GREEN with 0 slots: reason names the limiting item (cpu)` |
| E1 | 需求文档里有、清单里没有的 P0 只是警告 | `tests/test_backlog_check.py::BacklogCheckTest::test_prd_p0_missing_from_backlog_is_error` |
| E1 | 清单把 P0 改成 P2 完全不报 | `tests/test_backlog_check.py::BacklogCheckTest::test_prd_p0_downgraded_in_backlog_is_error` |
| E1 | 活跃任务依赖已取消任务不报错 | `tests/test_backlog_check.py::BacklogCheckTest::test_depends_on_dropped_task` |
| E1 | `src/auth/**` 与 `src/auth/login.ts` 并行不告警 | `tests/test_backlog_check.py::BacklogCheckTest::test_owns_directory_and_glob_overlap_warning` |
| E1 | 风险 2 的任务可配文档级验证 | `tests/test_backlog_check.py::BacklogCheckTest::test_risk2_needs_high_verification` |
| E1 | code/high 级任务没有验证命令 | `tests/test_backlog_check.py::BacklogCheckTest::test_code_and_high_need_verify_cmd` |
| E1 | 验收写“功能正常”能过 | `tests/test_backlog_check.py::BacklogCheckTest::test_vague_acceptance_is_error` |
| E1 | 关键路径上的人工任务是否被标出取决于数组顺序 | `tests/test_backlog_check.py::BacklogCheckTest::test_tied_predecessors_are_all_critical` |
| E1 | 存量项目已实现的 P0 被卡住（证据豁免） | `tests/test_backlog_check.py::BacklogCheckTest::test_implemented_evidence_exempts_from_task_coverage` |
| E1 | 需求来源缺失时不明示“未核对” | `tests/test_backlog_check.py::BacklogCheckTest::test_requirement_source_is_stated` |
| E2 | 代码块里的 `#` 注释截断章节 | `tests/test_doc_check_gaps.py::CodeFenceTest::test_arch_code_comment_does_not_cut_section` |
| E2 | 代码块注释截断需求块 | `tests/test_doc_check_gaps.py::CodeFenceTest::test_prd_code_comment_does_not_cut_requirement` |
| E2 | “依赖：无”算缺失 | `tests/test_doc_check_gaps.py::DependencyNoneTest::test_dependency_none_is_allowed` |
| E2 | `<input>`、`< 1.5s … >` 被当占位符 | `tests/test_doc_check_gaps.py::PlaceholderNarrowTest::test_tags_generics_and_inequalities` |
| E3 | P0 没做完、支付没接入标成 minor 就“可以上线” | `tests/test_doc_check.py::LaunchCheckTest::test_veto_failure_cannot_be_downgraded` |
| E3 | 否决项状态改“待确认”能过 | `tests/test_doc_check.py::LaunchCheckTest::test_veto_item_pending_is_at_most_conditional` |
| E3 | 否决项状态改“不适用”能过 | `tests/test_doc_check.py::LaunchCheckTest::test_applicable_veto_item_cannot_be_not_applicable` |
| E3 | 否决项适用性不看收费范围 | `tests/test_doc_check.py::LaunchCheckTest::test_free_release_may_skip_payment_veto` |
| E3 | 不对照清单，清单全未完成也能写“计划任务全部完成：通过” | `tests/test_doc_check.py::LaunchCheckTest::test_backlog_cross_check` |
| E3 | 不对照需求文档 | `tests/test_doc_check.py::LaunchCheckTest::test_prd_cross_check` |
| E3 | 抽查不先复核互相矛盾的项 | `tests/test_doc_check.py::LaunchCheckTest::test_recheck_first_lists_contradictions` |
| E4 | 调研报告写一行“离线模式”就免掉全部来源要求 | `tests/test_doc_check_gaps.py::OfflineAndSourcesTest::test_offline_is_flagged_unverified` |
| E4 | 来源全填搜索结果页也通过 | `tests/test_doc_check_gaps.py::OfflineAndSourcesTest::test_search_result_pages_are_not_sources` |
| E4 | “不适用”三个字豁免 P0 功能的页面（原型核对） | `tests/test_prototype_gaps.py::NaReasonTest::test_prd_not_applicable_without_reason_still_needs_a_page` |
| E4 | 需求文档界面状态“不适用”不带原因能过 | `tests/test_doc_check_gaps.py::NotApplicableReasonTest::test_feature_ui_not_applicable_needs_reason` |
| E4 | 模板只改 9 处就 0 错误 | `tests/test_doc_check_gaps.py::PlaceholderFullTextTest::test_template_with_a_few_edits_is_not_clean` |
| E4 | 模块依赖成环不报 | `tests/test_doc_check_gaps.py::ModuleCycleTest::test_cycle_is_error` |
| E4 | 存量环只拦新增 | `tests/test_doc_check_gaps.py::ModuleCycleTest::test_legacy_cycle_is_a_warning_new_edge_is_not` |
| E5 | 设计规范、页面说明、版本计划 0 字节也判“已完成” | `tests/test_stage_status_gaps.py::NoBodyIsNotDoneTest::test_zero_byte_docs` |
| E5 | 照模板拷出未填内容判完成 | `tests/test_stage_status_gaps.py::NoBodyIsNotDoneTest::test_template_copy` |
| E5 | 带 ADR 的架构被判成外来格式 | `tests/test_stage_status_gaps.py::MainArtifactFormatTest::test_adr_does_not_make_arch_foreign` |
| E5 | 上游内容改了但没改自报版本号，下游不过期 | `tests/test_stage_status_gaps.py::FingerprintStalenessTest::test_content_change_without_version_bump` |
| E5 | based_on 写提交号或留空永不过期 | `tests/test_stage_status_gaps.py::FingerprintStalenessTest::test_uncomparable_based_on` |
| E5 | 不存在的评审报告被接受 | `tests/test_stage_status_gaps.py::AuditReportTest::test_report_must_exist` |
| E5 | 外来计划回写状态后误报过期 | `tests/test_stage_status_gaps.py::SourceFingerprintTest::test_writeback_to_generated_backlog_is_not_a_source_change` |
| E5 | 输出只有错误条数、退出码恒为 0 | `tests/test_stage_status_gaps.py::OutputAndGateTest::test_errors_listed_and_gate` |
| E6 | 只有“直达某页”的流程算走通 P0 | `tests/test_prototype_gaps.py::P0FlowTest::test_goto_only_flow_does_not_cover_p0` |
| E6 | 有操作没终态断言也算走通 | `tests/test_prototype_gaps.py::P0FlowTest::test_action_without_end_assertion` |
| E6 | 带账号走查把已退出的会话重新注入（需 Playwright，本机缺时跳过，CI 强制跑） | `tests/test_prototype_gaps.py::WalkGapsTest::test_signed_out_session_is_not_restored` |
| E6 | 照模板拷出的空白页全部通过 | `tests/test_prototype_gaps.py::StateBlockContentTest::test_blank_template_page_fails` |
| E6 | 走查脚本测试在 CI 上永远跳过 | `tests/test_prototype_gaps.py::CiRunsWalkTest::test_workflow_installs_playwright` |
| E6 | CI 缺 Playwright 时悄悄跳过而非失败 | `tests/test_prototype_gaps.py::CiRunsWalkTest::test_playwright_present_when_required` |
| F1 | 代提交失败（身份残缺）状态仍是 done | `tests/test_cli_worker_boundary.sh::git 身份残缺（user.name 为空）：state=commit_failed 而不是 done` |
| F1 | 代提交落空（嵌套仓库提交成 gitlink）报 done | `tests/test_cli_worker_boundary.sh::嵌套仓库（有提交）：不再提交成 gitlink 并报 done` |
| F1 | worker 切了分支，分支上没有提交仍报 done | `tests/test_cli_worker_boundary.sh::worker 切了分支：state=commit_failed` |
| F1 | 残留 index.lock 导致提交失败仍报 done | `tests/test_cli_worker_boundary.sh::残留 index.lock：state=commit_failed` |
| F1 | 失败后清理工作区、改动丢失 | `tests/test_cli_worker_boundary.sh::代提交失败：原因写进状态，改动留在 worktree（不清理）` |
| F1 | 只配一半身份 + useConfigOnly 时未显式失败 | `tests/test_cli_worker_boundary.sh::只配了 user.email 且 useConfigOnly=true：显式失败` |
| F1 | 完全没配身份时改用“已授权的身份” | **汇报已声明不做** |
| F2 | 仓库内钩子目录（husky 式）里 worker 写的钩子在沙箱外执行 | `tests/test_cli_worker_boundary.sh::仓库内钩子目录里 worker 写的钩子（含 post-index-change）在代提交期间一个都不执行` |
| F2 | 子模块里伪造的 fsmonitor 被执行 | `tests/test_cli_worker_boundary.sh::子模块目录里伪造仓库的 core.fsmonitor 在代提交期间不执行` |
| F2 | 未显式指定 git 目录：`.git` 被换后其配置被执行 | `tests/test_cli_worker_boundary.sh::worktree 的 .git 被换成 worker 自己的仓库：它的配置（clean filter）不被执行` |
| F3 | `.env`、私钥、40MB 产物进了任务分支 | `tests/test_cli_worker_boundary.sh::没传归属：.env、私钥、40MB 产物不进 hq/<id>` |
| F3 | 临时报告等归属外改动进了任务分支 | `tests/test_cli_worker_boundary.sh::归属外的改动（临时报告、缓存、.env、被改和被删的无关文件）不进 hq/<id>` |
| F3 | 状态里看不出拦了什么 | `tests/test_cli_worker_boundary.sh::被拦的清单（路径和原因）写进状态，并标明未按归属过滤` |
| F3 | 超大小阈值不拦 | `tests/test_cli_worker_boundary.sh::默认阈值：超过 10MB 的文件被拦，原因里写明大小` |
| F4 | 没有完成通知（等任一完成） | `tests/test_cli_worker_lifecycle.sh::wait --id w1,w2：w1 一结束就返回` |
| F4 | 没有超时 | `tests/test_cli_worker_lifecycle.sh::wait 超时：退出码 124，event=timeout` |
| F4 | 没有空转检测 | `tests/test_cli_worker_lifecycle.sh::运行中的 status 带 idle_sec` |
| F4 | `stop` 杀不干净（忽略 TERM 的同组进程） | `tests/test_cli_worker_lifecycle.sh::同组里忽略 TERM 的进程，宽限期后对整个进程组 KILL` |
| F4 | `stop` 漏掉自建会话的后台进程 | `tests/test_cli_worker_lifecycle.sh::自建会话、已脱离父进程的后台进程也停掉` |
| F4 | 重启后 pid 复用误报运行中 | `tests/test_cli_worker_lifecycle.sh::pid 被无关进程复用：status 不报 running` |
| F4 | `stop` 杀掉复用 pid 的无关进程 | `tests/test_cli_worker_lifecycle.sh::stop 不杀复用了这个 pid 的无关进程` |
| F4 | 清理后同一任务号无法重启 | `tests/test_cli_worker_lifecycle.sh::合入并手工删掉 worktree 和分支后，同一任务号可以重新 start` |
| F4 | 命令行没装 `start` 仍返回成功 | `tests/test_cli_worker_lifecycle.sh::命令行没装 -> 退出码 2，什么都不建` |
| F4 | 任务说明超长 `start` 仍返回成功 | `tests/test_cli_worker_lifecycle.sh::简报经命令行参数传入且超过系统上限 -> 退出码 2` |
| F4 | 基线是远程分支时并发启动互相撞锁 | `tests/test_cli_worker_lifecycle.sh::4 个同时 start × 3 轮（基线 origin/main）：全部成功` |
| F4 | 执行 worker 自己给的验证命令 | `tests/test_cli_worker_lifecycle.sh::绝不执行 worker 自己给的验证命令` |
| F5 | `--env-file` 被当脚本执行 | `tests/test_cli_worker_boundary.sh::env 文件里的命令不被执行` |
| F5 | 值里有 `$` 被改写 | `tests/test_cli_worker_boundary.sh::不展开、带空格的值可用、引号去一层` |
| F5 | 与内部变量同名改掉脚本行为 | `tests/test_cli_worker_boundary.sh::与脚本内部变量同名（commit、ec、d、wt、brief）不改变脚本行为` |
| F5 | env 变量泄进代提交的 git | `tests/test_cli_worker_boundary.sh::env 文件的变量只进 CLI 进程，不进代提交的 git` |
| F6 | 无沙箱后端的 workspace-write 实际全权限、照常启动 | `tests/test_cli_worker_boundary.sh::的 workspace-write 实际没有沙箱：没有本项目的授权记录时默认拒绝` |
| F6 | 拒绝时不输出实际权限 | `tests/test_cli_worker_boundary.sh::的拒绝信息给出实际权限和授权命令` |
| F6 | 授权跨项目继承 | `tests/test_cli_worker_boundary.sh::授权按项目保存：另一个项目不继承` |
| F6 | 已脏文件只比状态、不比内容 | `tests/test_cli_worker_boundary.sh::无沙箱 worker 改了主工作区里本来就脏的文件：按内容比较能报出来` |
| F6 | 未声明隔离能力的后端被放行 | `tests/test_cli_worker_boundary.sh::没有声明隔离能力的后端按无沙箱处理：默认拒绝` |
| F7 | 先删后拷：安装包缺技能时旧副本没了还报成功 | `tests/test_install.sh::安装包缺技能 => --update 退出码 5，已装副本不动` |
| F7 | 复制失败/目录写不了时旧副本没了还报成功 | `tests/test_install.sh::复制失败 => 退出码 6，已装副本不动、暂存目录已清理` |
| F7 | 切换中途失败的回滚 | **汇报已声明不做** |
| F7 | `--uninstall --host codex` 把 claude 的副本也删了 | `tests/test_install.sh::--uninstall --host codex 不删 claude 的副本` |
| F7 | 被新版本移除的技能成了孤儿 | `tests/test_install.sh::--update 把孤儿副本移到备份目录` |
| F7 | 升级静默覆盖用户改过的校准表 | `tests/test_install.sh::本地改过 calibration.md => 列出差异、不覆盖（退出码 3）` |
| F7 | 升级还能降级 | `tests/test_install.sh::会降级 => 拒绝（退出码 3），副本不动` |
| F7 | 不刷新也不提醒已装的子代理模板和规则 | `tests/test_install.sh::--update 提示模板和规则过期，不擅自改` |
| F7 | `CHANGELOG.md` 不随安装带上 | `tests/test_install.sh::CHANGELOG.md 装进 hq 技能目录` |
| F7 | README 版本号没有测试看守 | `tests/test_release.sh::README 版本指针过期 => --check 退出 1 并给出行号` |
| F7 | 项目内副本版本号没有测试看守 | `tests/test_release.sh::项目内副本版本不同 => --check 退出 1` |
| F8 | 显式指定的思考深度被自动推荐覆盖 | `tests/test_assist_config.py::AssistConfigTest::test_auto_models_keeps_explicit_effort` |
| F8 | 项目级写入跳过校验 | `tests/test_assist_config.py::AssistConfigTest::test_project_set_checks_merged_settings` |
| F8 | 块状列表静默当成关闭 | `tests/test_assist_config.py::AssistConfigTest::test_block_list_is_read` |
| F8 | 不认识的写法不带行号报错 | `tests/test_assist_config.py::AssistConfigTest::test_unrecognized_syntax_reported_with_line` |
| F8 | 项目启用时继承的命令行被换掉 | `tests/test_assist_config.py::AssistConfigTest::test_project_enable_keeps_inherited_cli` |
| F8 | 模型只支持 high 时推荐渲染成 low | `tests/test_assist_config.py::AssistConfigTest::test_suggest_high_only_model_keeps_its_effort` |
| F8 | 模板渲染丢掉模型对应的深度 | `tests/test_install.sh::codex --model-map 模型#深度 写进 model_reasoning_effort` |
| F9 | 丢掉少于 8 个字符的行（价格、档位名） | `tests/test_fetch_page.py::FetchPageTest::test_short_lines_kept` |
| F9 | 验证码页返回成功 | `tests/test_fetch_page.py::FetchPageTest::test_captcha_page_not_success` |
| F9 | 登录墙返回成功 | `tests/test_fetch_page.py::FetchPageTest::test_login_wall_redirect_not_success` |
| F9 | 半截正文返回成功 | `tests/test_fetch_page.py::FetchPageTest::test_partial_transfer_not_success` |
| F9 | 不拦回环和私网地址 | `tests/test_fetch_page.py::FetchPageTest::test_cli_refuses_local_and_private` |
| F9 | 重定向到内网不拦 | `tests/test_fetch_page.py::FetchPageTest::test_redirect_to_internal_refused` |
| F10 | 漏查 git 用户名 | `tests/test_runs_persist.sh::AG-D05 姓名为空时用兜底身份提交` |
| F10 | 文件名含中文的记录取不回来 | `tests/test_runs_persist.sh::A-17 中文文件名的记录取回来了、内容对` |
| F10 | 同名整文件覆盖（分叉） | `tests/test_runs_persist.sh::A-18 同名分叉时退出码 5` |
| F10 | 旧副本盖掉分支上较新的记录 | `tests/test_runs_persist.sh::AG-22 分支上较新的记录没被旧副本盖掉` |
| F10 | 推送失败一次就把保存方式永久改成“随代码提交”且不问主人 | `tests/test_runs_persist.sh::推送失败提示：不改 PLAYBOOK，要改先问用户` |
| F11 | 子代理模板缺 `## 交付` 和 BLOCKERS，过不了交付判定 | `tests/test_install.sh::填好的交付块通过 scale.py delivered，没填的不算交付` |
| F11 | 三条测试断言受环境变量（CODEX_SANDBOX_NETWORK_DISABLED）影响 | `tests/test_cli_worker.sh::codex read-only -> no proxy commit` |
| F11 | 复盘回流提示词只跑 2 个测试入口 | `tests/test_release.sh::复盘反馈提示词跑的测试入口与 CI 相同` |
| F11 | 回流提示词只改 1 处版本号 | `tests/test_release.sh::复盘反馈提示词不升版本号，发版指向 scripts/bump-version.sh` |
| F12 | `--no-push` 之下运行记录归档仍会推送 | `tests/test_runs_persist.sh::--no-push 远程没有任何写入` |
| F12 | 推送、保存、清理没有一次授权决策（禁推时归档与备份远端零写入） | `tests/test_doc_consistency.py::MainFileKeepsHardRulesTest::test_one_authorization_table` |
| F12 | 要求清理全部临时分支 vs 没推成功就保留：未交付的工作区被清理 | `tests/test_cli_worker_lifecycle.sh::代提交失败（没交付）的不清理，改动留在 worktree` |
| S1 | 第 8 步 `git diff --stat` 看不见已提交的越界改动 | `tests/test_merge_gate.py::CommittedChangesTest::test_committed_out_of_scope_change_is_caught` |
| S1 | 第 8 步文档仍写无参数 diff | `tests/test_doc_wiring.py::S1MergeGateWiring::test_step8_drift_check_calls_the_gate` |
| S1 | 新增、删除未枚举 | `tests/test_merge_gate.py::CommittedChangesTest::test_added_and_deleted_files_are_enumerated` |
| S1 | 改名只看一端 | `tests/test_merge_gate.py::CommittedChangesTest::test_rename_reports_both_ends_and_checks_the_old_path` |
| S1 | 变基后把别人的提交算进候选 | `tests/test_merge_gate.py::BaselineTest::test_rebased_candidate_does_not_count_others_commits` |
| S1 | 未提交、未跟踪项不另列 | `tests/test_merge_gate.py::UncommittedTest::test_uncommitted_and_untracked_items_are_listed_separately` |
| S1 | 测试文件被删只提示复核（不直接拦） | `tests/test_merge_gate.py::ReviewFlagsTest::test_deleted_test_file_only_asks_for_review` |
| S1 | 新增跳过标记只提示复核 | `tests/test_merge_gate.py::ReviewFlagsTest::test_added_skip_marker_only_asks_for_review` |
| S1 | 归并前不确认还是同一个提交 | `tests/test_merge_gate.py::SameCommitTest::test_same_confirms_the_reviewed_commit_before_merging` |
| S1 | 没有改动的合法任务被拦 | `tests/test_merge_gate.py::EmptyTest::test_no_changes_pass_for_a_legitimate_no_change_task` |
| S1 | A 通道用同一入口 | `tests/test_merge_gate.py::UncommittedTest::test_worktree_of_an_a_channel_task` |
| S1 | W 通道 commit_failed 被当可归并 | `tests/test_merge_gate.py::WorkerTest::test_commit_failed_is_not_mergeable` |
| S1 | F 通道写界/独占取自锁表 | `tests/test_merge_gate.py::FederatedTest::test_lock_table_supplies_scope_and_hq_exclusive` |
| S1 | `/hq --sync` 不走同一门禁 | `tests/test_doc_wiring.py::S1MergeGateWiring::test_sync_uses_the_same_gate` |
| S1 | B 通道（云端会话推到远程的分支）越界改动不走同一门禁（第 3 波补） | `tests/test_merge_gate.py::CloudBranchTest::test_remote_branch_out_of_scope_change_is_caught` |
| S1 | B 通道远程分支审过后又被推了一次，合入的不是审过的提交（第 3 波补） | `tests/test_merge_gate.py::CloudBranchTest::test_remote_branch_pushed_again_is_not_the_reviewed_commit` |
| S2 | 进程退出就解锁后继 | `tests/test_record_delivery.py::FourStatesTest::test_exit_alone_unlocks_nothing` |
| S2 | 声明交付等同已验收 | `tests/test_record_delivery.py::FourStatesTest::test_claimed_done_is_not_accepted` |
| S2 | 已验收但没集成就解锁后继 | `tests/test_record_delivery.py::FourStatesTest::test_accepted_but_not_integrated_still_blocks` |
| S2 | W commit_failed 记成已提交 | `tests/test_record_delivery.py::FourStatesTest::test_w_commit_failed_means_not_committed` |
| S2 | 部分交付只查越界就把完成项标 DONE 并自动接力 | `tests/test_record_delivery.py::PartialTest::test_partial_sync_unlocks_only_items_that_were_each_accepted_and_integrated` |
| S2 | `/hq --sync` 文档仍直接标 DONE | `tests/test_doc_wiring.py::S2DeliveryWiring::test_sync_partial_no_longer_marks_done_directly` |
| S3 | 代码/文档/F 通道没有共用收口办法（分诊、轮数上限、不自动通过等 8 条） | `tests/test_doc_wiring.py::S3ReviewProtocol::test_protocol_exists_with_the_eight_rules` |
| S3 | 宿主文档不注明能否空历史派发 | `tests/test_doc_wiring.py::S3ReviewProtocol::test_every_host_doc_says_whether_reviews_get_an_empty_history` |
| S3 | 第 8 步“高风险审候选/合入后复测”两处写法相反 | `tests/test_doc_wiring.py::S3ReviewProtocol::test_high_risk_wording_is_one_rule` |
| S3 | F 通道仍要求 0 Medium（与裁决 1 冲突） | `tests/test_doc_wiring.py::S3ReviewProtocol::test_f_channel_closing_follows_ruling_1` |
| S3 | 审核意见格式与记录命令对不上 | `tests/test_doc_wiring.py::S3ReviewProtocol::test_review_record_format_matches_record_py` |
| S4 | 派发时不整批登记 | `tests/test_record.py::RegisterTest::test_batch_registration_stamps_time_and_starts_the_run` |
| S4 | 中断后不能按任务号读回 | `tests/test_record.py::RegisterTest::test_show_one_task_reads_back_after_an_interruption` |
| S4 | 派生的审核任务、重试没有登记 | `tests/test_record.py::RegisterTest::test_derived_review_task_can_be_added_later` |
| S4 | 主会话手写事实类字段 | `tests/test_record.py::FinishTest::test_main_session_cannot_write_fact_fields` |
| S4 | A 通道（无 worker 目录）时间戳不由脚本打 | `tests/test_record.py::FinishTest::test_a_channel_without_worker_dir_gets_times_from_the_script` |
| S4 | W 通道事实不从 worker 状态补 | `tests/test_record.py::FinishTest::test_w_channel_takes_minutes_and_commit_from_the_worker_dir` |
| S4 | 写入不即时校验 | `tests/test_record.py::FinishTest::test_invalid_judgement_is_refused_before_writing` |
| S4 | 不返回运行中告警（预算 80%、费用未知） | `tests/test_record.py::WarningsTest::test_running_warnings_ride_along` |
| S4 | 台账任务表靠手写 | `tests/test_record.py::LedgerTest::test_task_table_is_rendered_between_markers_and_free_text_is_kept` |
| S5 | 入口不分流（控制命令、小任务、从零） | `tests/test_doc_consistency.py::EntryTriageTest::test_three_routes` |
| S5 | 控制命令进入编排 | `tests/test_doc_consistency.py::EntryTriageTest::test_control_commands_do_not_orchestrate` |
| S5 | 可选模式仍在主文件 | `tests/test_doc_consistency.py::ModesTest::test_mode_sections_moved_out` |
| S5 | 权限、质量门槛、停止条件被一起移走 | `tests/test_doc_consistency.py::MainFileKeepsHardRulesTest::test_quality_gates_and_stops` |
| S5 | description 超 500 字符（815） | `tests/test_doc_consistency.py::DescriptionAndTitleTest::test_descriptions_within_500` |
| S5 | 推送、保存、清理的授权散落多处 | `tests/test_doc_consistency.py::MainFileKeepsHardRulesTest::test_one_authorization_table` |
| S5 | dsh 档位表两处不一致 | `tests/test_doc_consistency.py::ContradictionsTest::test_dsh_tiers_live_in_host_doc_only` |
| S5 | 辅助能否做评审说法矛盾 | `tests/test_doc_consistency.py::ContradictionsTest::test_assist_may_add_opinions_but_not_count` |
| S5 | 只读调研最高 T2 与阶段技能 T3 侦察矛盾 | `tests/test_doc_consistency.py::ContradictionsTest::test_read_only_research_tier` |
| S5 | 标题带版本号 | `tests/test_doc_consistency.py::DescriptionAndTitleTest::test_titles_have_no_version` |
| S5 | 九处查找命令不统一 | `tests/test_doc_consistency.py::ContradictionsTest::test_skill_root_lookup_is_unified` |
| S5 | 小任务受“3 次工具调用”限制的说法矛盾 | `tests/test_doc_consistency.py::ContradictionsTest::test_small_tasks_rule_agrees` |
| S5 | 并行写同一份文档 | `tests/test_doc_consistency.py::ContradictionsTest::test_parallel_writers_write_fragments` |
| S5 | `--skip research` 不传到需求阶段 | `tests/test_doc_consistency.py::ContradictionsTest::test_skip_research_reaches_prd` |
| S5 | 第 1 步确定性读取没有脚本化 | `tests/test_preflight.py::PreflightTest::test_repo_facts` |
| S5 | preflight 越权替主会话做判断（工具可用性、授权） | `tests/test_preflight.py::PreflightTest::test_leaves_judgement_to_main_session` |
| S5 | 体量增量无提醒 / 设了硬上限 | `tests/test_doc_consistency.py::SizeReminderTest::test_size_increment_reminder` |
| S6 | 蓝图判“可跳过”没有本阶段证据 | `tests/test_stage_status_s6.py::SkipEvidenceTest::test_ok_without_evidence_is_not_skippable` |
| S6 | 阶段变了评审证据不过期、且全量重查 | `tests/test_stage_status_s6.py::SkipEvidenceTest::test_review_goes_stale_when_the_stage_changes_and_only_that_stage_is_rechecked` |
| S6 | 不存在的评审报告算证据 | `tests/test_stage_status_s6.py::SkipEvidenceTest::test_review_report_must_exist` |
| S6 | 例外没有原因和批准人也算 | `tests/test_stage_status_s6.py::SkipEvidenceTest::test_exception_needs_reason_and_approver` |
| S6 | 下一步命令写死 R1 | `tests/test_stage_status_s6.py::NextCommandTest::test_uses_the_first_release_that_still_has_work` |
| S6 | 文档里下一步命令仍写死 | `tests/test_doc_wiring.py::S6BlueprintWiring::test_plan_stage_next_step_is_not_hard_coded` |
| S6 | 没有发布回执也显示已上线 | `tests/test_stage_status_s6.py::ReleaseReceiptTest::test_done_release_without_receipt_is_pending` |
| S6 | 回执缺候选/版本/环境/冒烟/观察结果也收 | `tests/test_stage_status_s6.py::ReleaseReceiptTest::test_receipt_needs_every_fact` |
| C1(W2) | P0 需求没有页面不报 | `tests/test_stage_status_trace.py::TraceTableTest::test_p0_without_page_is_an_error` |
| C1(W2) | P0 需求没有模块不报 | `tests/test_stage_status_trace.py::TraceTableTest::test_p0_without_module_is_an_error` |
| C1(W2) | P0 需求没有任务不报 | `tests/test_stage_status_trace.py::TraceTableTest::test_p0_without_task_is_an_error` |
| C1(W2) | 已取消任务也算覆盖 | `tests/test_stage_status_trace.py::TraceTableTest::test_dropped_tasks_do_not_cover` |
| C1(W2) | 下游引用需求文档里没有的编号 | `tests/test_stage_status_trace.py::UnknownIdTest::test_task_naming_an_unknown_requirement_is_an_error` |
| C1(W2) | 同一构件、环境、范围的冒烟不复用 | `tests/test_stage_status_trace.py::SmokeReuseTest::test_same_artifact_env_and_scope_is_reused` |
| C1(W2) | 构件变了仍复用 | `tests/test_stage_status_trace.py::SmokeReuseTest::test_changed_artifact_needs_a_rerun` |
| C1(W2) | 环境变了仍复用 | `tests/test_stage_status_trace.py::SmokeReuseTest::test_changed_env_needs_a_rerun` |
| C1(W2) | 失败结果被复用 | `tests/test_stage_status_trace.py::SmokeReuseTest::test_failed_result_is_never_reused` |
| C1(W2) | 冒烟记录不沿用项目已有入口和回滚记录 | `tests/test_stage_status_trace.py::SmokeReuseTest::test_record_needs_entry_rollback_and_the_rest` |
| C1(W2) | 自动部署 | `tests/test_stage_status_trace.py::SmokeReuseTest::test_never_deploys` |
| C2(W2) | 技能文档没有视觉改动的验收要求 | `tests/test_wave2_wiring.py::C2RecipesTest::test_visual_recipe` |
| C2(W2) | 没有“改前/批准目标/改后”截图对照工具 | `tests/test_visual_diff.py::CompareTest::test_target_comparison` |
| C2(W2) | 截图不按路由、视口、主题抽样（需 Playwright，本机缺时跳过） | `tests/test_visual_diff.py::CaptureTest::test_routes_viewports_and_themes_then_compare` |
| C2(W2) | 重构没有“先锁定行为”要求 | `tests/test_wave2_wiring.py::C2RecipesTest::test_refactor_recipe` |
| C2(W2) | 修 bug 不留“先失败、后通过”证据 | `tests/test_wave2_wiring.py::C2RecipesTest::test_bugfix_recipe` |
| C2(W2) | 需求升级不先做影响分析 | `tests/test_wave2_wiring.py::C2RecipesTest::test_upgrade_recipe_analyses_impact_before_aligning_docs` |
| C2(W2) | 小修也要读 recipe | `tests/test_wave2_wiring.py::C2RecipesTest::test_small_fix_path_reads_no_recipe` |
| C2(W2) | recipe 不能组合 / 非按需加载 | `tests/test_wave2_wiring.py::C2RecipesTest::test_entry_routes_each_recipe_and_allows_combining` |
| C3(W2) | 任务说明不内联入口、命令和基线（冷启动 7.3 万 token） | `tests/test_wave2_wiring.py::C3ColdStartTest::test_brief_inlines_entry_commands_and_baseline` |
| C3(W2) | 新建速览文件（新工作区里没有） | `tests/test_wave2_wiring.py::C3ColdStartTest::test_no_overview_file` |
| C3(W2) | `--pack` 和 W 通道不同样内联 | `tests/test_wave2_wiring.py::C3ColdStartTest::test_pack_and_w_channel_inline_the_same` |
| C3(W2) | 外部任务包缺入口时不提示 | `tests/test_wave2_wiring.py::C3PackHintTest::test_missing_entry_gets_a_cold_start_hint` |
| C3(W2) | 对比口径没写或造数据 | `tests/test_wave2_wiring.py::C3ColdStartTest::test_comparison_caliber_documented_without_inventing_data` |
| C3(W2) | 用真实数据比较首个有效动作耗时、总 token、返工 | **汇报已声明不做** |
| E1(W3) | 回归类改动没有“合入即结案”，只能一直待验证 | `tests/test_metrics_verify_method.py::Regression::test_regression_entry_closes_on_merge` |
| E1(W3) | 写了回归、但还有要等数据或观察的条件也被结案 | `tests/test_metrics_verify_method.py::Regression::test_regression_with_wait_for_data_condition_is_not_closed` |
| E1(W3) | 观察类到期后被当成已验证（无事故自动结案） | `tests/test_metrics_verify_method.py::Observation::test_observation_past_due_date_is_parked_not_verified` |
| E1(W3) | 机器表达式达到就盖掉观察条件 | `tests/test_metrics_verify_method.py::Observation::test_no_incident_never_verifies` |
| E1(W3) | 旧条目被脚本批量重新分类 | `tests/test_metrics_verify_method.py::Output::test_unmarked_entries_are_not_reclassified` |
| E2(W3) | 复盘不读上一次报告，否决过的建议没有来源 | `tests/test_retro_wiring.py::E2Writeback::test_step1_reads_previous_report` |
| E2(W3) | 没有新建议时“已达到”的结论无处回写 | `tests/test_retro_wiring.py::E2Writeback::test_prompt_does_not_depend_on_new_suggestions` |
| E2(W3) | 回传提示词把状态没变的条目也写进去 | `tests/test_retro_wiring.py::E2Writeback::test_prompt_template_carries_status_and_evidence_only` |
| E2(W3) | 只回传状态有变化的条目要有机器依据 | `tests/test_metrics_verify_method.py::Metric::test_metric_short_sample_is_unchanged` |
| E3(W3) | 阶段运行字段 metrics.py 完全不汇总 | `tests/test_metrics_stages.py::FewSamples::test_grouped_by_blueprint` |
| E3(W3) | 样本不足也出汇总和信号 | `tests/test_metrics_stages.py::FewSamples::test_insufficient_sample_only_observes` |
| E3(W3) | 缺失率看不到（无效值不算缺失） | `tests/test_metrics_stages.py::Enough::test_missing_rates` |
| E4(W3) | 对照表里引用的用例不存在或被改名 | `tests/test_regression_map.py::RegressionMapTest::test_every_case_exists` |
| E5(W3) | 宿主映射表核实日期和待核实项混写、两处不一致 | `tests/test_host_verification.py::Calibration::test_two_places_agree` |
| E5(W3) | 借更新宿主表顺手换掉 Claude Code 的 T3/T4 型号 | `tests/test_host_verification.py::Calibration::test_claude_code_mapping` |

## 汇报已声明不做

| 条目 | 子反例 | 出处 |
|---|---|---|
| B2 | W 通道没回信时等部分交付或改用静态分片 | 脚本不能替主会话“等部分交付”，W 分片仍跑到做完（5-第0波其余条目实施汇报 第三节；分包 B.md） |
| D2 | 容器里负载读的是整台宿主机 | 定稿改法栏未写，D2 负载仍读整台宿主机（5-第0波其余条目实施汇报 第三节） |
| F1 | 完全没配身份时改用“已授权的身份” | 完全没配时仍用 hq-worker 兜底（4-第0波优先5组实施汇报 第二节） |
| F7 | 切换中途失败的回滚 | “切换中途失败的回滚没有自动化测试”（5-第0波其余条目实施汇报 第三节） |
| C3(W2) | 用真实数据比较首个有效动作耗时、总 token、返工 | record.py 不记首个有效动作耗时，无可比样本，只写口径（7-第2波实施汇报 第五节） |
