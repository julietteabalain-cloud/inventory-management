<template>
  <div class="restocking">
    <div class="page-header">
      <h2>{{ t('restocking.title') }}</h2>
      <p>{{ t('restocking.description') }}</p>
    </div>

    <div v-if="loading" class="loading">{{ t('common.loading') }}</div>
    <div v-else-if="error" class="error">{{ error }}</div>
    <div v-else>
      <div class="card">
        <div class="budget-row">
          <label for="budget-slider" class="budget-label">{{ t('restocking.budgetSlider') }}</label>
          <input
            id="budget-slider"
            v-model.number="budget"
            class="budget-slider"
            type="range"
            min="0"
            max="100000"
            step="1000"
          />
        </div>
        <div class="stats-grid readout">
          <div class="stat-card info">
            <div class="stat-label">{{ t('restocking.budget') }}</div>
            <div class="stat-value">{{ money(budget) }}</div>
          </div>
          <div class="stat-card">
            <div class="stat-label">{{ t('restocking.selectedTotal') }}</div>
            <div class="stat-value">{{ money(selectedTotal) }}</div>
          </div>
          <div :class="['stat-card', isOverBudget ? 'danger' : 'success']">
            <div class="stat-label">{{ t('restocking.remaining') }}</div>
            <div class="stat-value">{{ money(remainingBudget) }}</div>
          </div>
        </div>
      </div>

      <div v-if="successOrder" class="success-message" role="status">
        {{ t(successOrder.lead_time_days === 1 ? 'restocking.orderSuccessOneDay' : 'restocking.orderSuccess', {
          id: successOrder.id,
          days: successOrder.lead_time_days,
          date: formatDate(successOrder.expected_delivery)
        }) }}
        <router-link to="/orders">{{ t('restocking.viewOrders') }}</router-link>
      </div>
      <div v-if="submitError" class="error">{{ submitError }}</div>

      <div class="card">
        <div v-if="lines.length === 0" class="empty-state">{{ t('restocking.empty') }}</div>
        <template v-else>
          <div class="table-container">
            <table>
              <thead>
                <tr>
                  <th>{{ t('restocking.table.select') }}</th>
                  <th>{{ t('restocking.table.sku') }}</th>
                  <th>{{ t('restocking.table.item') }}</th>
                  <th>{{ t('restocking.table.trend') }}</th>
                  <th>{{ t('restocking.table.gap') }}</th>
                  <th>{{ t('restocking.table.quantity') }}</th>
                  <th>{{ t('restocking.table.unitCost') }}</th>
                  <th>{{ t('restocking.table.lineTotal') }}</th>
                  <th>{{ t('restocking.table.supplier') }}</th>
                  <th>{{ t('restocking.table.leadTime') }}</th>
                </tr>
              </thead>
              <tbody>
                <tr v-for="line in lines" :key="line.item_sku">
                  <td>
                    <input
                      type="checkbox"
                      :checked="line.selected"
                      :aria-label="t('restocking.table.select')"
                      @change="toggleLine(line, $event.target.checked)"
                    />
                  </td>
                  <td><strong>{{ line.item_sku }}</strong></td>
                  <td>{{ translateProductName(line.item_name) }}</td>
                  <td>
                    <span :class="['badge', line.trend]">{{ trendLabel(line.trend) }}</span>
                  </td>
                  <td>{{ line.gap }}</td>
                  <td>
                    <input
                      class="qty-input"
                      type="number"
                      min="1"
                      :max="line.gap"
                      step="1"
                      :value="line.quantity"
                      @change="setQuantity(line, $event)"
                    />
                  </td>
                  <td>{{ money(line.unit_cost, 2) }}</td>
                  <td>{{ money(line.quantity * line.unit_cost, 2) }}</td>
                  <td>{{ line.supplier_name }}</td>
                  <td>{{ t(line.lead_time_days === 1 ? 'orders.leadTimeDay' : 'orders.leadTimeDays', { days: line.lead_time_days }) }}</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div class="actions">
            <span class="selected-count">{{ t('restocking.selectedCount', { count: selectedLines.length }) }}</span>
            <span v-if="isOverBudget" class="warning-text">{{ t('restocking.overBudget') }}</span>
            <button
              class="place-order-btn"
              type="button"
              :disabled="!canSubmit"
              @click="placeOrder"
            >
              {{ submitting ? t('restocking.submitting') : t('restocking.placeOrder') }}
            </button>
          </div>
        </template>
      </div>
    </div>
  </div>
</template>

<script>
import { ref, computed, watch, onMounted } from 'vue'
import { api } from '../api'
import { useI18n } from '../composables/useI18n'
import { formatCurrencyWithDecimals } from '../utils/currency'

export default {
  name: 'Restocking',
  setup() {
    const { t, currentLocale, currentCurrency, translateProductName } = useI18n()

    const loading = ref(true)
    const error = ref(null)
    const items = ref([])
    const budget = ref(10000)
    // User overrides keyed by SKU: { selected?: boolean, quantity?: number }.
    // Cleared whenever the budget changes so the table returns to the recommendation.
    const edits = ref({})
    const submitting = ref(false)
    const submitError = ref(null)
    const successOrder = ref(null)

    const money = (amount, decimals = 0) =>
      formatCurrencyWithDecimals(amount, currentCurrency.value, decimals)

    const formatDate = (value) => {
      const date = new Date(value)
      if (isNaN(date.getTime())) return '-'
      return date.toLocaleDateString(currentLocale.value === 'ja' ? 'ja-JP' : 'en-US', {
        year: 'numeric',
        month: 'short',
        day: 'numeric'
      })
    }

    const trendLabel = (trend) => {
      const key = `restocking.trend.${trend}`
      const label = t(key)
      return label === key ? trend : label
    }

    // Recommendation rule (computed client-side so slider ticks need no request):
    // 1. gap = forecasted_demand - quantity_on_hand; items with gap <= 0 need no restock.
    // 2. Priority: 'increasing' trend first, then larger gap first.
    // 3. Greedy fill: for each item in priority order buy min(gap, floor(remaining / unit_cost)).
    //    Items that can't afford even one unit are skipped; partial fills are allowed so
    //    the budget goes to the most urgent items first and leftover funds to later ones.
    const recommendations = computed(() => {
      const candidates = items.value
        .map(item => ({
          ...item,
          gap: (item.forecasted_demand || 0) - (item.quantity_on_hand || 0)
        }))
        .filter(item => item.gap > 0 && item.unit_cost > 0)
        .sort((a, b) => {
          const aInc = a.trend === 'increasing' ? 0 : 1
          const bInc = b.trend === 'increasing' ? 0 : 1
          if (aInc !== bInc) return aInc - bInc
          return b.gap - a.gap
        })

      let remaining = budget.value
      const result = []
      for (const item of candidates) {
        const qty = Math.min(item.gap, Math.floor(remaining / item.unit_cost))
        if (qty <= 0) continue
        remaining -= qty * item.unit_cost
        result.push({ ...item, quantity: qty })
      }
      return result
    })

    // Recommendations merged with user edits (selection + quantity)
    const lines = computed(() =>
      recommendations.value.map(rec => {
        const edit = edits.value[rec.item_sku] || {}
        return {
          ...rec,
          selected: edit.selected !== undefined ? edit.selected : true,
          quantity: edit.quantity !== undefined ? edit.quantity : rec.quantity
        }
      })
    )

    const selectedLines = computed(() => lines.value.filter(l => l.selected))
    const selectedTotal = computed(() =>
      selectedLines.value.reduce((sum, l) => sum + l.quantity * l.unit_cost, 0)
    )
    // Small epsilon avoids float noise on decimal unit costs
    const isOverBudget = computed(() => selectedTotal.value > budget.value + 1e-6)
    const remainingBudget = computed(() => budget.value - selectedTotal.value)

    const canSubmit = computed(() =>
      selectedLines.value.length > 0 && !isOverBudget.value && !submitting.value
    )

    watch(budget, () => {
      edits.value = {}
      submitError.value = null
    })

    const updateEdit = (sku, patch) => {
      edits.value = { ...edits.value, [sku]: { ...(edits.value[sku] || {}), ...patch } }
    }

    const toggleLine = (line, checked) => {
      updateEdit(line.item_sku, { selected: checked })
    }

    // Clamp typed quantity to [1, gap] and to what the budget still allows
    // given the other selected lines. If even 1 unit is unaffordable the
    // line stays at 1 and the over-budget warning disables ordering.
    const setQuantity = (line, event) => {
      let qty = Math.floor(Number(event.target.value))
      if (!Number.isFinite(qty)) qty = line.quantity
      qty = Math.max(1, Math.min(line.gap, qty))
      if (line.selected) {
        const others = selectedTotal.value - line.quantity * line.unit_cost
        const affordable = Math.floor((budget.value - others + 1e-6) / line.unit_cost)
        qty = Math.max(1, Math.min(qty, affordable))
      }
      event.target.value = qty
      updateEdit(line.item_sku, { quantity: qty })
    }

    const placeOrder = async () => {
      if (!canSubmit.value) return
      submitting.value = true
      submitError.value = null
      successOrder.value = null
      try {
        successOrder.value = await api.createRestockingOrder({
          items: selectedLines.value.map(l => ({ item_sku: l.item_sku, quantity: l.quantity })),
          budget: budget.value
        })
        // Reset to the fresh recommendation for the current budget
        edits.value = {}
      } catch (err) {
        submitError.value = err.response?.data?.detail || t('restocking.orderFailed')
      } finally {
        submitting.value = false
      }
    }

    const loadData = async () => {
      try {
        loading.value = true
        error.value = null
        const data = await api.getDemandForecasts()
        items.value = data.items || data
      } catch (err) {
        error.value = t('restocking.loadFailed')
        console.error('Load error:', err)
      } finally {
        loading.value = false
      }
    }

    onMounted(loadData)

    return {
      t,
      loading,
      error,
      budget,
      lines,
      selectedLines,
      selectedTotal,
      remainingBudget,
      isOverBudget,
      canSubmit,
      submitting,
      submitError,
      successOrder,
      money,
      formatDate,
      trendLabel,
      translateProductName,
      toggleLine,
      setQuantity,
      placeOrder
    }
  }
}
</script>

<style scoped>
.budget-row {
  display: flex;
  align-items: center;
  gap: 1rem;
  margin-bottom: 1rem;
}

.budget-label {
  font-weight: 600;
  color: #0f172a;
  white-space: nowrap;
}

.budget-slider {
  flex: 1;
  accent-color: #2563eb;
}

.readout {
  margin-bottom: 0;
}

.readout .stat-value {
  font-size: 1.75rem;
}

.qty-input {
  width: 5rem;
  padding: 0.25rem 0.5rem;
  border: 1px solid #cbd5e1;
  border-radius: 6px;
  color: #0f172a;
}

.empty-state {
  text-align: center;
  padding: 2rem;
  color: #64748b;
}

.actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  gap: 1rem;
  margin-top: 1rem;
}

.selected-count {
  color: #64748b;
  font-size: 0.875rem;
}

.warning-text {
  color: #991b1b;
  font-size: 0.875rem;
}

.place-order-btn {
  background: #2563eb;
  color: white;
  border: none;
  border-radius: 6px;
  padding: 0.625rem 1.25rem;
  font-weight: 600;
  cursor: pointer;
}

.place-order-btn:hover:not(:disabled) {
  background: #1d4ed8;
}

.place-order-btn:disabled {
  background: #cbd5e1;
  cursor: not-allowed;
}

.success-message {
  background: #ecfdf5;
  border: 1px solid #a7f3d0;
  color: #065f46;
  padding: 1rem;
  border-radius: 8px;
  margin-bottom: 1.25rem;
  font-size: 0.938rem;
}

.success-message a {
  margin-left: 0.5rem;
  color: #2563eb;
  font-weight: 600;
}
</style>
