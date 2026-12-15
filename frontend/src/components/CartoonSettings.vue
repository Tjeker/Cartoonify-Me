<script setup>
import { computed, onMounted, ref, watch, watchEffect } from 'vue'
import { mdiRestore } from '@mdi/js'
import { fetchCartoonOptions } from '../api'

// The parent owns both values: v-model:method and v-model:settings.
const method = defineModel('method', { type: String, default: 'classical' })
const settings = defineModel('settings', { type: Object, required: true })
// Read-only for the parent: a short label of the current choice, used to name result variants.
const summary = defineModel('summary', { type: String, default: '' })
const props = defineProps({ disabled: { type: Boolean, default: false } })

const options = ref(null)
const loadError = ref('')

const CLASSICAL_LABELS = { soft: 'Soft', klassisch: 'Classic comic', poster: 'Poster' }
// Diffusion intensity = img2img strength. Below ~0.55 the people in a photo stay
// recognizable; above it the anime base model redraws faces in its own scheme.
const INTENSITIES = [
  { value: 0.5, title: 'Subtle' },
  { value: 0.65, title: 'Medium' },
  { value: 0.8, title: 'Strong' }
]
const METHOD_LABELS = { classical: 'Classical', diffusion: 'Diffusion', whitebox: 'White-box GAN' }

const styleItems = computed(() => {
  if (!options.value) return []
  if (method.value === 'whitebox') return []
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
const whitebox = computed(() => options.value?.whitebox)

watchEffect(() => {
  if (!options.value) return
  const style = styleItems.value.find((item) => item.value === settings.value.style)
  const detail =
    method.value === 'whitebox'
      ? 'Strength ' + Number(settings.value.strength ?? 1).toFixed(1)
      : style?.title
  const intensity =
    method.value === 'diffusion'
      ? INTENSITIES.find((item) => item.value === settings.value.strength)?.title ||
        'Transformation ' + settings.value.strength
      : ''
  summary.value = [METHOD_LABELS[method.value], detail, intensity].filter(Boolean).join(' · ')
})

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
  if (currentMethod === 'whitebox') return { ...whitebox.value.defaults }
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
  const style = {
    classical: options.value.classical.default,
    diffusion: diffusion.value.defaults.style
  }[value]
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
    <!-- Simple view: method and one of our tuned style presets. -->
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
        <v-btn value="whitebox" :disabled="!whitebox.available">White-box GAN</v-btn>
      </v-btn-toggle>
      <v-select
        v-if="method !== 'whitebox'"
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
    </div>

    <!-- Diffusion only: how far the result may move away from the photo. -->
    <div v-if="method === 'diffusion'" class="d-flex flex-wrap align-center ga-3">
      <span class="text-body-medium">Intensity</span>
      <v-btn-toggle
        :model-value="settings.strength"
        color="primary"
        variant="outlined"
        density="comfortable"
        divided
        :disabled="disabled"
        @update:model-value="set('strength', $event ?? settings.strength)"
      >
        <v-btn v-for="item in INTENSITIES" :key="item.value" :value="item.value">{{ item.title }}</v-btn>
      </v-btn-toggle>
      <span class="text-body-small text-medium-emphasis">Subtle keeps people recognizable.</span>
    </div>

    <p v-if="method === 'whitebox'" class="text-body-small text-medium-emphasis">
      Pretrained White-box Cartoonization GAN (Wang &amp; Yu, 2020); one fixed style, no prompt.
    </p>
    <p v-else-if="!diffusion.available" class="text-body-small text-medium-emphasis">
      Diffusion is not installed on this server (needs torch and diffusers).
    </p>
    <p v-else-if="method === 'diffusion'" class="text-body-small text-medium-emphasis">
      Runs on {{ diffusion.device.toUpperCase() }}, about 5 s per image on a GPU.
      <span v-if="!diffusion.loaded">The first image also loads the model and can take a few minutes.</span>
    </p>

    <!-- Expert view: every parameter, labelled with the technique it controls. -->
    <v-expansion-panels variant="accordion" flat>
      <v-expansion-panel title="Custom settings">
        <v-expansion-panel-text>
          <div class="d-flex justify-end">
            <v-btn
              :prepend-icon="mdiRestore"
              variant="text"
              size="small"
              :disabled="disabled"
              @click="resetToStyle()"
              >Reset to style</v-btn
            >
          </div>

          <!-- White-box: generator output, then a guided filter removes its artifacts. -->
          <v-row v-if="method === 'whitebox'" dense>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.strength"
                label="Strength"
                hint="Blend of raw generator output (0) and guided-filter result (1)"
                persistent-hint
                min="0"
                max="1"
                step="0.1"
                thumb-label
                :disabled="disabled"
                @update:model-value="set('strength', $event)"
              />
            </v-col>
          </v-row>

          <!-- Classical pipeline: bilateral filter -> k-means -> Canny outlines. -->
          <v-row v-else-if="method === 'classical'" dense>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.sigma_color"
                label="Smoothing"
                hint="Bilateral filter (edge-preserving)"
                persistent-hint
                min="10"
                max="250"
                step="5"
                thumb-label
                :disabled="disabled"
                @update:model-value="set('sigma_color', $event)"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.iterations"
                label="Smoothing passes"
                hint="Bilateral filter, applied repeatedly"
                persistent-hint
                min="1"
                max="5"
                step="1"
              show-ticks="always"
                thumb-label
                :disabled="disabled"
                @update:model-value="set('iterations', $event)"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.k_colors"
                label="Colors"
                hint="k-means color quantization"
                persistent-hint
                min="2"
                max="32"
                step="1"
                thumb-label
                :disabled="disabled"
                @update:model-value="set('k_colors', $event)"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.edge_thickness"
                label="Line thickness"
                hint="Dilation of the Canny edge mask"
                persistent-hint
                min="1"
                max="5"
                step="1"
              show-ticks="always"
                thumb-label
                :disabled="disabled"
                @update:model-value="set('edge_thickness', $event)"
              />
            </v-col>
            <v-col cols="12">
              <v-range-slider
                v-model="cannyRange"
                label="Edge thresholds"
                hint="Canny hysteresis thresholds (low / high)"
                persistent-hint
                min="0"
                max="255"
                step="5"
                thumb-label
                :disabled="disabled"
              />
            </v-col>
          </v-row>

          <!-- Diffusion: denoising strength and the weights of the three adapters. -->
          <template v-else>
            <v-row dense>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.strength"
                label="Transformation"
                hint="Img2img strength: lower stays closer to the photo; 1 = from noise as in the paper (faces get lost)"
                persistent-hint
                min="0.3"
                max="1"
                step="0.05"
                thumb-label
                :disabled="disabled"
                @update:model-value="set('strength', $event)"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.style_weight"
                label="Style strength"
                hint="LoRA weight (style adapter)"
                persistent-hint
                min="0"
                max="2"
                step="0.05"
                thumb-label
                :disabled="disabled || settings.style === 'anime'"
                @update:model-value="set('style_weight', $event)"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.semantic_weight"
                label="Photo content"
                hint="IP-Adapter weight (semantic adapter, CLIP image embedding)"
                persistent-hint
                min="0"
                max="1.5"
                step="0.05"
                thumb-label
                :disabled="disabled"
                @update:model-value="set('semantic_weight', $event)"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.superpixel_weight"
                label="Colors &amp; regions"
                hint="ControlNet Tile on SLIC superpixels"
                persistent-hint
                min="0"
                max="1.5"
                step="0.05"
                thumb-label
                :disabled="disabled"
                @update:model-value="set('superpixel_weight', $event)"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.canny_weight"
                label="Outlines"
                hint="ControlNet Canny"
                persistent-hint
                min="0"
                max="1.5"
                step="0.05"
                thumb-label
                :disabled="disabled"
                @update:model-value="set('canny_weight', $event)"
              />
            </v-col>
            </v-row>
            <p class="text-body-small text-medium-emphasis mt-4 mb-1">Preprocessing and sampling</p>
            <v-row dense>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.n_segments"
                label="Superpixels"
                hint="SLIC: number of segments"
                persistent-hint
                min="100"
                max="2000"
                step="50"
                thumb-label
                :disabled="disabled"
                @update:model-value="set('n_segments', $event)"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.superpixel_blur"
                label="Superpixel blur"
                hint="Gaussian blur (sigma) before ControlNet Tile"
                persistent-hint
                min="0"
                max="10"
                step="0.5"
                thumb-label
                :disabled="disabled"
                @update:model-value="set('superpixel_blur', $event)"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-slider
                :model-value="settings.steps"
                label="Steps"
                hint="DPM++ 2M Karras sampling steps"
                persistent-hint
                min="10"
                max="50"
                step="1"
                thumb-label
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
                hint="Pre-filter that removes fine texture before edge detection"
                persistent-hint
                variant="outlined"
                density="compact"
                :disabled="disabled"
                @update:model-value="set('edge_smoothing', $event)"
              />
            </v-col>
            <v-col cols="12" sm="6">
              <v-number-input
                :model-value="settings.seed"
                label="Seed"
                hint="Starting noise; same seed = same image"
                persistent-hint
                :min="0"
                :max="2147483647"
                variant="outlined"
                density="compact"
                control-variant="stacked"
                :disabled="disabled"
                @update:model-value="set('seed', $event ?? 0)"
              />
            </v-col>
            </v-row>
          </template>
        </v-expansion-panel-text>
      </v-expansion-panel>
    </v-expansion-panels>
  </div>
  <v-progress-linear v-else indeterminate color="primary" aria-label="Loading styles" />
</template>
