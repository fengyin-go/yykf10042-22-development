<template>
  <section class="page" data-module="handover">
    <header class="page-head">
      <div>
        <h2>巡检排期租约交接</h2>
        <p class="page-desc">
          可到期租约与交接凭据：同一排期同时只有一个有效租约；报告凭凭据受理，
          完成回执唯一，办结结果同步到排期待办；晚到材料保留原人原轮次。
        </p>
      </div>
    </header>

    <article class="handover-card">
      <h3>剧本复演（确定性时钟）</h3>
      <p class="hint">每个剧本独立运行，内置不变量断言；可整组复演。</p>
      <div class="page-actions wrap">
        <button
          v-for="item in replayOptions"
          :key="item.name"
          class="btn"
          type="button"
          :data-testid="`replay-${item.name}`"
          @click="replay(item.name)"
        >
          {{ item.label }}
        </button>
      </div>
      <p v-if="replayError" class="error-text">{{ replayError }}</p>
      <pre v-if="replayLogs.length" class="replay-log" data-testid="replay-log">{{ replayLogs.join('\n') }}</pre>
    </article>

    <article class="handover-card">
      <h3>交互会话</h3>
      <p class="hint">手动推进模拟时刻，观察租约到期、接续、船位资格与回查落定。</p>
      <div class="page-actions wrap">
        <button class="btn primary" data-testid="new-session" type="button" @click="newSession">
          新建交接会话
        </button>
        <button class="btn" type="button" :disabled="!sessionId" @click="refreshAll">
          刷新快照与视图
        </button>
        <button class="btn" type="button" :disabled="!sessionId" @click="advanceClock">
          推进时刻 +1
        </button>
      </div>

      <div v-if="lastMessage" class="notice-line" data-testid="session-message">{{ lastMessage }}</div>

      <div v-if="snapshot" class="grid-two">
        <div class="sub-card">
          <h4>登记 / 领取 / 报送</h4>
          <label class="create-field"><span>计划日期</span>
            <input v-model="form.planDate" data-testid="f-plan-date" /></label>
          <label class="create-field"><span>路线（如 S08）</span>
            <input v-model="form.routeCode" data-testid="f-route" /></label>
          <label class="create-field"><span>班组</span>
            <input v-model="form.crew" data-testid="f-crew" /></label>
          <button class="btn" type="button" @click="doRegister">登记排期</button>

          <label class="create-field"><span>排期ID</span>
            <input v-model.number="form.scheduleId" data-testid="f-schedule-id" type="number" /></label>
          <label class="create-field"><span>领取班组</span>
            <input v-model="form.claimCrew" data-testid="f-claim-crew" /></label>
          <label class="create-field"><span>租约时长</span>
            <input v-model.number="form.ttl" data-testid="f-ttl" type="number" /></label>
          <button class="btn" type="button" @click="doClaim">领取租约（返回交接凭据）</button>

          <label class="create-field"><span>交接凭据</span>
            <input v-model="form.credential" data-testid="f-credential" /></label>
          <label class="create-field"><span>报告编号</span>
            <input v-model="form.reportCode" data-testid="f-report-code" /></label>
          <label class="create-field"><span>巡检结果</span>
            <input v-model="form.result" data-testid="f-result" /></label>
          <div class="page-actions wrap">
            <button class="btn" type="button" @click="doSubmit">报送报告</button>
            <button class="btn" type="button" @click="doConfirm">完成确认（凭有效凭据受理）</button>
            <button class="btn" type="button" @click="doApplyBerth">申请船位</button>
          </div>

          <h4>回查 / 现场验收点</h4>
          <label class="create-field"><span>报告ID</span>
            <input v-model.number="form.reportId" data-testid="f-report-id" type="number" /></label>
          <div class="page-actions wrap">
            <button class="btn" type="button" @click="doResolve(true)">在途回查=受理</button>
            <button class="btn" type="button" @click="doResolve(false)">在途回查=未受理</button>
          </div>
          <label class="create-field"><span>现场点名称</span>
            <input v-model="form.pointName" data-testid="f-point" /></label>
          <div class="page-actions wrap">
            <button class="btn" type="button" @click="doSignoff">现场签收</button>
            <button class="btn" type="button" @click="doArchive(true)">归档清单（含本报告）</button>
            <button class="btn" type="button" @click="doArchive(false)">归档清单（不含本报告）</button>
          </div>
        </div>

        <div class="sub-card">
          <h4>S08 交接视图</h4>
          <pre v-if="view" class="view-log" data-testid="handover-view">{{ viewText }}</pre>
          <p v-else class="hint">选择排期后刷新查看。</p>

          <h4>排期待办</h4>
          <table class="data-table compact">
            <thead><tr><th>ID</th><th>路线</th><th>班组</th><th>状态</th><th>办结归属</th></tr></thead>
            <tbody>
              <tr v-for="row in snapshot.schedules" :key="String(row.id)">
                <td>{{ row.id }}</td><td>{{ row.route_code }}</td><td>{{ row.crew }}</td>
                <td>{{ row.status }}</td><td>{{ row.completed_crew ?? '—' }}</td>
              </tr>
            </tbody>
          </table>

          <h4>租约</h4>
          <table class="data-table compact">
            <thead><tr><th>轮次</th><th>班组</th><th>凭据</th><th>到期</th><th>状态</th></tr></thead>
            <tbody>
              <tr v-for="row in snapshot.leases" :key="String(row.id)">
                <td>{{ row.round_no }}</td><td>{{ row.crew }}</td>
                <td class="mono">{{ row.credential_code }}</td>
                <td>{{ row.expires_at }}</td><td>{{ row.status }}</td>
              </tr>
            </tbody>
          </table>

          <h4>报告 / 完成回执 / 船位</h4>
          <table class="data-table compact">
            <thead><tr><th>#</th><th>班组/轮</th><th>编号</th><th>状态</th><th>闸门/回执</th></tr></thead>
            <tbody>
              <tr v-for="row in snapshot.reports" :key="String(row.id)">
                <td>{{ row.id }}</td><td>{{ row.crew }}·R{{ row.round_no }}</td>
                <td>{{ row.report_code }}</td><td>{{ row.status }}</td>
                <td>{{ row.gate ?? row.receipt_code ?? '—' }}</td>
              </tr>
            </tbody>
          </table>
          <table class="data-table compact">
            <thead><tr><th>回执</th><th>归属班组</th><th>船位资格</th></tr></thead>
            <tbody>
              <tr v-for="r in snapshot.receipts" :key="String(r.code)">
                <td class="mono">{{ r.code }}</td><td>{{ r.crew }}</td><td>—</td>
              </tr>
              <tr v-for="b in snapshot.berths" :key="String(b.id)">
                <td class="mono">船位#{{ b.id }}</td><td>{{ b.crew }}</td><td>{{ b.status }}</td>
              </tr>
            </tbody>
          </table>
        </div>
      </div>
    </article>
  </section>
</template>

<script setup lang="ts">
import { computed, ref } from 'vue'

import {
  applyBerth,
  claimLease,
  confirmReport,
  createSession,
  getSnapshot,
  getView,
  onsiteArchive,
  onsiteSignoff,
  registerSchedule,
  resolveReport,
  runReplay,
  submitReport,
  tickClock,
  type HandoverView,
  type Snapshot,
} from '@/api/handover-service'

const replayOptions = [
  { name: 'all', label: '整组复演' },
  { name: 'expired', label: '剧本一 断线到期接续' },
  { name: 'onsite_with_s08', label: '剧本二A 清单带S08' },
  { name: 'onsite_without_s08', label: '剧本二B 清单不带S08' },
  { name: 'inflight_accepted', label: '剧本三A 在途已受理' },
  { name: 'inflight_rejected', label: '剧本三B 在途未受理' },
]

const replayLogs = ref<string[]>([])
const replayError = ref('')
const sessionId = ref('')
const snapshot = ref<Snapshot | null>(null)
const view = ref<HandoverView | null>(null)
const lastMessage = ref('')

const form = ref({
  planDate: '2026-12-02',
  routeCode: 'S08',
  crew: '甲班',
  scheduleId: 1,
  claimCrew: '甲班',
  ttl: 10,
  credential: '',
  reportCode: '',
  result: '',
  reportId: 1,
  pointName: '现场验收点#3',
})

const viewText = computed(() => (view.value ? JSON.stringify(view.value, null, 2) : ''))

async function replay(name: string) {
  replayError.value = ''
  try {
    const result = await runReplay(name)
    replayLogs.value = result.logs
    if (!result.ok) replayError.value = `存在失败剧本：${result.failures.join('、')}`
  } catch (error) {
    replayError.value = error instanceof Error ? error.message : '复演失败'
  }
}

async function newSession() {
  const result = await createSession(0)
  sessionId.value = result.session_id ?? ''
  lastMessage.value = `已建会话 ${sessionId.value}`
  await refreshAll()
}

async function refreshAll() {
  if (!sessionId.value) return
  snapshot.value = await getSnapshot(sessionId.value)
  if (form.value.scheduleId) {
    view.value = await getView(sessionId.value, Number(form.value.scheduleId))
  }
}

async function advanceClock() {
  const result = await tickClock(sessionId.value, 1)
  lastMessage.value = `${result.message}，当前时刻 ${result.now}，到期租约 ${(result.expired_lease_ids ?? []).join(',') || '无'}`
  await refreshAll()
}

async function run(action: () => Promise<{ ok: boolean; message: string; entry?: Record<string, unknown> }>) {
  try {
    const result = await action()
    lastMessage.value = result.ok ? result.message : `被拒绝：${result.message}`
    if (result.entry?.credential_code) form.value.credential = String(result.entry.credential_code)
    if (result.entry?.id && 'round_no' in result.entry) form.value.reportId = Number(result.entry.id)
    await refreshAll()
  } catch (error) {
    lastMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

function doRegister() {
  return run(() => registerSchedule(
    sessionId.value, form.value.planDate, form.value.routeCode, form.value.crew))
}
function doClaim() {
  return run(() => claimLease(
    sessionId.value, Number(form.value.scheduleId), form.value.claimCrew, Number(form.value.ttl)))
}
function doSubmit() {
  return run(() => submitReport(
    sessionId.value, Number(form.value.scheduleId), form.value.credential,
    form.value.result, form.value.reportCode))
}
function doConfirm() {
  return run(() => confirmReport(
    sessionId.value, Number(form.value.scheduleId), form.value.credential,
    Number(form.value.reportId)))
}
function doApplyBerth() {
  return run(() => applyBerth(
    sessionId.value, Number(form.value.scheduleId), form.value.credential))
}
function doResolve(accepted: boolean) {
  return run(() => resolveReport(
    sessionId.value, Number(form.value.scheduleId), Number(form.value.reportId), accepted))
}
function doSignoff() {
  return run(() => onsiteSignoff(
    sessionId.value, Number(form.value.scheduleId), form.value.credential,
    Number(form.value.reportId), form.value.pointName))
}
function doArchive(withReport: boolean) {
  const ids = withReport ? [Number(form.value.reportId)] : []
  const listId = withReport ? 'LIST-WITH-S08' : 'LIST-WITHOUT-S08'
  return run(() => onsiteArchive(
    sessionId.value, form.value.pointName, listId, ids))
}
</script>

<style scoped>
.handover-card {
  background: #fff;
  border: 1px solid #e3e7ee;
  border-radius: 10px;
  padding: 16px 18px;
  margin-bottom: 18px;
}
.hint { color: #6b7280; font-size: 13px; margin: 6px 0 12px; }
.wrap { flex-wrap: wrap; }
.replay-log, .view-log {
  background: #0f172a;
  color: #d7e3f4;
  border-radius: 8px;
  padding: 12px;
  font-size: 12px;
  line-height: 1.6;
  overflow: auto;
  max-height: 360px;
}
.notice-line {
  margin: 10px 0;
  padding: 8px 12px;
  background: #eef4ff;
  border-left: 3px solid #3b6fe0;
  border-radius: 4px;
  font-size: 13px;
}
.grid-two {
  display: grid;
  grid-template-columns: minmax(280px, 1fr) minmax(360px, 1.4fr);
  gap: 16px;
}
.sub-card { border: 1px solid #eef1f5; border-radius: 8px; padding: 12px; }
.sub-card h4 { margin: 12px 0 8px; }
.compact { font-size: 12px; }
.mono { font-family: ui-monospace, monospace; }
@media (max-width: 900px) {
  .grid-two { grid-template-columns: 1fr; }
}
</style>
