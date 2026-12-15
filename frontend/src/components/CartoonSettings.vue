<script setup>
import { computed, watch, watchEffect } from 'vue'
import { mdiRestore } from '@mdi/js'

// Settings for our two pipelines (classical, diffusion). The method itself is chosen in the
// "Method" dropdown of MainComponent; this component is used twice:
//   section="quick":  style (+ intensity for diffusion), next to the method dropdown
//   section="custom": every parameter in an expandable panel below the image
const settings = defineModel('settings', { type: Object, required: true })
// Read-only for the parent: a short label of the current choice, used to name result variants.
const summary = defineModel('summary', { type: String, default: '' })
const props = defineProps({
  method: { type: String, required: true },
  options: { type: Object, required: true },
  section: { type: String, default: 'quick' },
  disabled: { type: Boolean, default: false }
})

const CLASSICAL_LABELS = { soft: 'Soft', klassisch: 'Classic comic', poster: 'Poster' }
// Diffusion intensity = img2img strength. Below ~0.55 the people in a photo stay
// recognizable; above it the anime base model redraws faces in its own scheme.
const INTENSITIES = [
  { value: 0.5, title: 'Subtle' },
  { value: 0.65, title: 'Medium' },
  { value: 0.8, title: 'Strong' }
]
const METHOD_LABELS = { classical: 'Classical', diffusion: 'Diffusion' }

const diffusion = computed(() => props.options.diffusion)

const styleItems = computed(() => {
  if (props.method === 'classical') {
    return Object.keys(props.options.classical.styles).map((key) => ({
      value: key,
      title: CLASSICAL_LABELS[key] || key
    }))
  }
  return Object.entries(diffusion.value.styles).map(([key, style]) => ({
    value: key,
    title: style.label
  }))
})

// A style is a preset: choosing it resets every slider to the values of that style.
function presetFor(method, style) {
  if (method === 'classical') {
    const preset = props.options.classical.styles[style]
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
  settings.value = presetFor(props.method, style)
}

function set(key, value) {
  settings.value = { ...settings.value, [key]: value }
}

// Range slider for the two Canny thresholds (low <= high).
const cannyRange = computed({
  get: () => [settings.value.canny_low, settings.value.canny_high],
  set: ([low, high]) => {
    settings.value = { ...settings.value, canny_low: low, canny_high: high }
  }
})

if (props.section === 'quick') {
  // New method in the dropdown: start from its default style, unless the settings already
  // belong to it (a restored variant brings its own settings).
  watch(
    () => props.method,
    (method) => {
      if (!styleItems.value.some((item) => item.value === settings.value.style)) {
        resetToStyle(method === 'classical' ? props.options.classical.default : diffusion.value.defaults.style)
      }
    },
    { immediate: true }
  )

  watchEffect(() => {
    const style = styleItems.value.find((item) => item.value === settings.value.style)
    const intensity =
      props.method === 'diffusion'
        ? INTENSITIES.find((item) => item.value === settings.value.strength)?.title ||
          'Transformation ' + settings.value.strength
        : ''
    summary.value = [METHOD_LABELS[props.method], style?.title, intensity].filter(Boolean).join(' · ')
  })

  // After the first finished diffusion request the server keeps the model loaded.
  watch(
    () => props.disabled,
    (busy, wasBusy) => {
      if (wasBusy && !busy && props.method === 'diffusion') diffusion.value.loaded = true
    }
  )
}
</script>

<template>
  <!-- Quick view: one of our tuned style presets (and the intensity for diffusion). -->
  <div v-if="section === 'quick'" class="d-flex flex-column ga-3">
    <v-select
      :model-value="settings.style"
      :items="styleItems"
      label="Style"
      :disabled="disabled"
      hide-details
      @update:model-value="resetToStyle"
    />
    <template v-if="method === 'diffusion'">
      <v-select
        :model-value="settings.strength"
        :items="INTENSITIES"
        label="Intensity"
        hint="Subtle keeps people recognizable."
        persistent-hint
        :disabled="disabled"
        @update:model-value="set('strength', $event)"
      />
      <p class="text-body-small text-medium-emphasis my-0">
        Runs on {{ diffusion.device.toUpperCase() }}, about 5 s per image.
        <span v-if="!diffusion.loaded">The first image also loads the model (up to a few minutes).</span>
      </p>
    </template>
  </div>

  <!-- Expert view: every parameter, labelled with the technique it controls. -->
  <div v-else>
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

          <!-- Classical pipeline: bilateral filter -> k-means -> Canny outlines. -->
          <v-row v-if="method === 'classical'" dense>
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
</template>
