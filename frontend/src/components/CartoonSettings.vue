<script setup>
import { computed, onMounted, ref, watch } from 'vue'
import { mdiRestore } from '@mdi/js'
import { fetchCartoonOptions } from '../api'

// The parent owns both values: v-model:method and v-model:settings.
const method = defineModel('method', { type: String, default: 'classical' })
const settings = defineModel('settings', { type: Object, required: true })
const props = defineProps({ disabled: { type: Boolean, default: false } })

const options = ref(null)
const loadError = ref('')

const CLASSICAL_LABELS = { soft: 'Soft', klassisch: 'Classic comic', poster: 'Poster' }

const styleItems = computed(() => {
  if (!options.value) return []
  if (method.value === 'classical') {
    return Object.keys(options.value.classical.styles).map((key) => ({
      value: key,
      title: CLASSICAL_LABELS[key] || key
    }))
  }
  return Object.entries(options.value.diffusion.styles).map(([key, style]) => ({
    value: key,
    title: style.label
  }))
})

const diffusion = computed(() => options.value?.diffusion)

// After the first finished diffusion request the server keeps the model loaded.
watch(
  () => props.disabled,
  (busy, wasBusy) => {
    if (wasBusy && !busy && method.value === 'diffusion' && diffusion.value) {
      diffusion.value.loaded = true
    }
  }
)

// A style is a preset: choosing it resets every slider to the values of that style.
function presetFor(currentMethod, style) {
  if (currentMethod === 'classical') {
    const preset = options.value.classical.styles[style]
    return {
      style,
      sigma_color: preset.sigma_color,
      iterations: preset.iterations,
      k_colors: preset.k_colors,
      canny_low: preset.canny_low,
      canny_high: preset.canny_high,
      edge_thickness: preset.edge_thickness
    }
  }
  return {
    ...diffusion.value.defaults,
    style,
    // Each LoRA has its own recommended strength (CartoonStyle.weight in diffusion.py).
    style_weight: diffusion.value.styles[style].weight
  }
}

function resetToStyle(style = settings.value.style) {
  settings.value = presetFor(method.value, style)
}

function changeMethod(value) {
  if (!value || value === method.value) return
  method.value = value
  const style = value === 'classical' ? options.value.classical.default : diffusion.value.defaults.style
  settings.value = presetFor(value, style)
}

// Range slider for the two Canny thresholds (low <= high).
const cannyRange = computed({
  get: () => [settings.value.canny_low, settings.value.canny_high],
  set: ([low, high]) => {
    settings.value = { ...settings.value, canny_low: low, canny_high: high }
  }
})

function set(key, value) {
  settings.value = { ...settings.value, [key]: value }
}

onMounted(async () => {
  try {
    options.value = await fetchCartoonOptions()
    // Start with the classical pipeline: it works on every machine, also without a GPU.
    method.value = 'classical'
    resetToStyle(options.value.classical.default)
  } catch {
    loadError.value = 'The cartoon styles could not be loaded. Is the backend running?'
  }
})
</script>

<template>
  <v-alert v-if="loadError" type="error" density="compact" role="alert">{{ loadError }}</v-alert>
  <div v-else-if="options" class="d-flex flex-column ga-2">
    <div class="d-flex flex-wrap align-center ga-3">
      <v-btn-toggle
        :model-value="method"
        mandatory
        color="primary"
        variant="outlined"
        density="comfortable"
        divided
        :disabled="disabled"
        @update:model-value="changeMethod"
      >
        <v-btn value="classical">Classical</v-btn>
        <v-btn value="diffusion" :disabled="!diffusion.available">Diffusion</v-btn>
      </v-btn-toggle>
      <v-select
        :model-value="settings.style"
        :items="styleItems"
        label="Style"
        variant="outlined"
        density="compact"
        hide-details
        style="min-width: 200px"
        :disabled="disabled"
        @update:model-value="resetToStyle"
      />
      <v-btn
        :prepend-icon="mdiRestore"
        variant="text"
        size="small"
        :disabled="disabled"
        @click="resetToStyle()"
        >Reset sliders</v-btn
      >
    </div>

    <p v-if="!diffusion.available" class="text-body-small text-medium-emphasis">
      Diffusion is not installed on this server (needs torch and diffusers).
    </p>
    <p v-else-if="method === 'diffusion'" class="text-body-small text-medium-emphasis">
      Runs on {{ diffusion.device.toUpperCase() }}, about 10 s per image on a GPU.
      <span v-if="!diffusion.loaded">The first image also loads the model and can take a few minutes.</span>
    </p>

    <!-- Classical pipeline: bilateral filter -> k-means -> Canny outlines. -->
    <v-row v-if="method === 'classical'" dense>
      <v-col cols="12" sm="6">
        <v-slider
          :model-value="settings.sigma_color"
          label="Smoothing"
          min="10"
          max="250"
          step="5"
          thumb-label
          hide-details
          :disabled="disabled"
          @update:model-value="set('sigma_color', $event)"
        />
      </v-col>
      <v-col cols="12" sm="6">
        <v-slider
          :model-value="settings.iterations"
          label="Smoothing passes"
          min="1"
          max="5"
          step="1"
          show-ticks="always"
          thumb-label
          hide-details
          :disabled="disabled"
          @update:model-value="set('iterations', $event)"
        />
      </v-col>
      <v-col cols="12" sm="6">
        <v-slider
          :model-value="settings.k_colors"
          label="Colors"
          min="2"
          max="32"
          step="1"
          thumb-label
          hide-details
          :disabled="disabled"
          @update:model-value="set('k_colors', $event)"
        />
      </v-col>
      <v-col cols="12" sm="6">
        <v-slider
          :model-value="settings.edge_thickness"
          label="Line thickness"
          min="1"
          max="5"
          step="1"
          show-ticks="always"
          thumb-label
          hide-details
          :disabled="disabled"
          @update:model-value="set('edge_thickness', $event)"
        />
      </v-col>
      <v-col cols="12">
        <v-range-slider
          v-model="cannyRange"
          label="Edge thresholds"
          min="0"
          max="255"
          step="5"
          thumb-label
          hide-details
          :disabled="disabled"
        />
      </v-col>
    </v-row>

    <!-- Diffusion: weights of the three adapters (paper: style 1.0, semantic 0.5, superpixel 0.7, canny 0.3). -->
    <template v-else>
      <v-row dense>
        <v-col cols="12" sm="6">
          <v-slider
            :model-value="settings.style_weight"
            label="Style strength"
            min="0"
            max="2"
            step="0.05"
            thumb-label
            hide-details
            :disabled="disabled || settings.style === 'anime'"
            @update:model-value="set('style_weight', $event)"
          />
        </v-col>
        <v-col cols="12" sm="6">
          <v-slider
            :model-value="settings.semantic_weight"
            label="Photo content"
            min="0"
            max="1.5"
            step="0.05"
            thumb-label
            hide-details
            :disabled="disabled"
            @update:model-value="set('semantic_weight', $event)"
          />
        </v-col>
        <v-col cols="12" sm="6">
          <v-slider
            :model-value="settings.superpixel_weight"
            label="Colors &amp; regions"
            min="0"
            max="1.5"
            step="0.05"
            thumb-label
            hide-details
            :disabled="disabled"
            @update:model-value="set('superpixel_weight', $event)"
          />
        </v-col>
        <v-col cols="12" sm="6">
          <v-slider
            :model-value="settings.canny_weight"
            label="Outlines"
            min="0"
            max="1.5"
            step="0.05"
            thumb-label
            hide-details
            :disabled="disabled"
            @update:model-value="set('canny_weight', $event)"
          />
        </v-col>
      </v-row>
      <v-expansion-panels variant="accordion" flat>
        <v-expansion-panel title="Advanced">
          <v-expansion-panel-text>
            <v-row dense>
              <v-col cols="12" sm="6">
                <v-slider
                  :model-value="settings.n_segments"
                  label="Superpixels"
                  min="100"
                  max="2000"
                  step="50"
                  thumb-label
                  hide-details
                  :disabled="disabled"
                  @update:model-value="set('n_segments', $event)"
                />
              </v-col>
              <v-col cols="12" sm="6">
                <v-slider
                  :model-value="settings.superpixel_blur"
                  label="Superpixel blur"
                  min="0"
                  max="10"
                  step="0.5"
                  thumb-label
                  hide-details
                  :disabled="disabled"
                  @update:model-value="set('superpixel_blur', $event)"
                />
              </v-col>
              <v-col cols="12" sm="6">
                <v-slider
                  :model-value="settings.steps"
                  label="Steps"
                  min="10"
                  max="50"
                  step="1"
                  thumb-label
                  hide-details
                  :disabled="disabled"
                  @update:model-value="set('steps', $event)"
                />
              </v-col>
              <v-col cols="12" sm="6">
                <v-select
                  :model-value="settings.edge_smoothing"
                  :items="[
                    { value: 'bilateral', title: 'Bilateral (ours)' },
                    { value: 'gaussian', title: 'Gaussian' },
                    { value: 'none', title: 'None (paper)' }
                  ]"
                  label="Smoothing before Canny"
                  variant="outlined"
                  density="compact"
                  hide-details
                  :disabled="disabled"
                  @update:model-value="set('edge_smoothing', $event)"
                />
              </v-col>
              <v-col cols="12" sm="6">
                <v-number-input
                  :model-value="settings.seed"
                  label="Seed"
                  :min="0"
                  :max="2147483647"
                  variant="outlined"
                  density="compact"
                  control-variant="stacked"
                  hide-details
                  :disabled="disabled"
                  @update:model-value="set('seed', $event ?? 0)"
                />
              </v-col>
            </v-row>
          </v-expansion-panel-text>
        </v-expansion-panel>
      </v-expansion-panels>
    </template>
  </div>
  <v-progress-linear v-else indeterminate color="primary" aria-label="Loading styles" />
</template>
