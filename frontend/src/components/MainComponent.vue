<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { mdiClose, mdiUpload } from '@mdi/js'
import {
  applyImageBlur,
  applyImageWhitebox,
  cartoonifyImage,
  downloadPhoto,
  fetchCartoonOptions,
  processingErrorMessage
} from '../api'
import { MAX_UPLOAD_BYTES } from '../config'
import { addLocalPhoto, store } from '../store'
import CartoonSettings from './CartoonSettings.vue'
import PhotoPreview from './PhotoPreview.vue'

// ref() creates a value Vue tracks: use .value in JavaScript, but not in the template.
const fileInput = ref(null)
const processedImage = ref('')
const showProcessed = ref(false)
const isLoading = ref(false)
const errorMessage = ref('')
let pendingRequest
const method = ref('blur')
const delta = ref(1)

// Classical and Diffusion come with their own style presets and sliders (CartoonSettings).
const cartoonOptions = ref(null)
const settings = ref({})
const summary = ref('')
const hasCartoonSettings = computed(
  () => cartoonOptions.value && (method.value === 'classical' || method.value === 'diffusion')
)

const methods = computed(() => [
  { title: 'Blur', value: 'blur' },
  { title: 'Whitebox', value: 'whitebox' },
  { title: 'Classical', value: 'classical', props: { disabled: !cartoonOptions.value } },
  {
    title: 'Diffusion',
    value: 'diffusion',
    props: { disabled: !cartoonOptions.value?.diffusion.available }
  }
])

onMounted(async () => {
  try {
    cartoonOptions.value = await fetchCartoonOptions()
  } catch {
    // Without the options only Blur and Whitebox stay selectable.
  }
})

const variants = ref([])
const selectedVariant = ref(null)
let variantNumber = 0

// Discard the previous result and release its temporary browser URL.
function clearProcessing() {
  if (processedImage.value) URL.revokeObjectURL(processedImage.value)
  for (const variant of variants.value) {
    if (variant.url !== processedImage.value) URL.revokeObjectURL(variant.url)
  }
  variants.value = []
  selectedVariant.value = null
  variantNumber = 0
  processedImage.value = ''
  showProcessed.value = false
}

function cancelProcessing() {
  pendingRequest?.abort()
  pendingRequest = undefined
  isLoading.value = false
}

// Changing photos resets the comparison and cancels any unfinished processing request.
watch(
  () => store.selectedImage,
  () => {
    cancelProcessing()
    clearProcessing()
    errorMessage.value = ''
  },
  { flush: 'sync' }
)

onBeforeUnmount(() => {
  cancelProcessing()
  clearProcessing()
})

// Check uploads before adding them to the shared photo list.
function handleImageUpload(file) {
  if (!file) {
    store.selectedImage = null
    return
  }
  errorMessage.value = ''
  if (file.size > MAX_UPLOAD_BYTES) {
    errorMessage.value = 'Images must be 10 MiB or smaller.'
    return
  }
  addLocalPhoto(file)
}

async function applyProcessing() {
  const image = store.selectedImage
  if (!image || isLoading.value) return
  const requestedMethod = method.value
  const requestedDelta = delta.value
  const requestedSettings = { ...settings.value }
  const requestedSummary = summary.value
  const controller = new AbortController()
  pendingRequest = controller
  isLoading.value = true
  errorMessage.value = ''

  try {
    // Local uploads already contain a File; CEWE originals must be downloaded first.
    const blob =
      image.source === 'local'
        ? image.file
        : await downloadPhoto(image.id, store.session.cldId, { signal: controller.signal })

    if (controller.signal.aborted || store.selectedImage !== image) return
    if (blob.size > MAX_UPLOAD_BYTES) {
      errorMessage.value = 'The original image exceeds the 10 MiB upload limit.'
      return
    }
    // Send the image to Python, then turn the returned PNG bytes into a displayable URL.
    let result
    if (requestedMethod === 'whitebox') {
      result = await applyImageWhitebox(blob, image.name, requestedDelta, controller.signal)
    } else if (requestedMethod === 'classical' || requestedMethod === 'diffusion') {
      // Our pipelines receive the slider values as one JSON field (validated by the backend).
      result = await cartoonifyImage(requestedMethod, blob, image.name, requestedSettings, controller.signal)
    } else {
      result = await applyImageBlur(blob, image.name, controller.signal)
    }

    if (controller.signal.aborted || store.selectedImage !== image) return
    const variant = {
      id: crypto.randomUUID(),
      number: ++variantNumber,
      url: URL.createObjectURL(result),
      method: requestedMethod,
      delta: requestedMethod === 'whitebox' ? requestedDelta : null,
      settings: requestedSettings,
      label:
        requestedMethod === 'whitebox'
          ? `Whitebox Strength ${requestedDelta.toFixed(1)}`
          : requestedMethod === 'blur'
            ? 'Blur'
            : requestedSummary
    }
    variants.value.push(variant)
    selectVariant(variant)
  } catch (error) {
    if (!controller.signal.aborted) {
      const message = await processingErrorMessage(error)
      if (!controller.signal.aborted) errorMessage.value = message
    }
  } finally {
    if (pendingRequest === controller) {
      pendingRequest = undefined
      isLoading.value = false
    }
  }
}

function selectVariant(variant) {
  selectedVariant.value = variant
  processedImage.value = variant.url
  showProcessed.value = true
  method.value = variant.method
  if (variant.method === 'whitebox') delta.value = variant.delta
  if (variant.method === 'classical' || variant.method === 'diffusion') settings.value = { ...variant.settings }
}

function removeVariant(id) {
  const index = variants.value.findIndex((variant) => variant.id === id)
  if (index < 0) return
  const [removed] = variants.value.splice(index, 1)
  URL.revokeObjectURL(removed.url)
  if (selectedVariant.value?.id === id) {
    const replacement = variants.value.at(-1)
    selectedVariant.value = replacement ?? null
    processedImage.value = replacement?.url ?? ''
    if (replacement) {
      method.value = replacement.method
      if (replacement.method === 'whitebox') delta.value = replacement.delta
      if (replacement.method === 'classical' || replacement.method === 'diffusion') {
        settings.value = { ...replacement.settings }
      }
    } else {
      showProcessed.value = false
    }
  }
}

function clearVariants() {
  cancelProcessing()
  clearProcessing()
}
</script>

<template>
  <v-container tag="section" class="d-flex align-center justify-center fill-height" aria-labelledby="blur-title">
    <v-card width="100%" max-width="850" class="pa-4" elevation="1">
      <v-card-title>
        <h2 id="blur-title" class="my-0 text-headline">Cartoonify</h2>
      </v-card-title>
      <v-card-text>
        <p class="mb-4">Upload an image or select a photo from the gallery.</p>
        <v-alert v-if="errorMessage" type="error" class="mb-4" role="alert">
          {{ errorMessage }}
        </v-alert>
        <v-row align="center">
          <v-col cols="12" sm="8">
            <v-sheet color="background" rounded border class="position-relative overflow-hidden">
              <!-- Keep both previews mounted: v-show only hides them, avoiding reloads and flashes. -->
              <PhotoPreview
v-if="store.selectedImage" v-show="!showProcessed" :image="store.selectedImage" :height="300"
                :size="720" />
              <v-img
v-if="processedImage" v-show="showProcessed" :src="processedImage" :transition="false" eager
                :alt="selectedVariant ? 'Variant ' + selectedVariant.number + ': ' + selectedVariant.label : 'Processed image'" :height="300" width="100%" />
              <v-sheet
v-if="!store.selectedImage" tag="button" type="button" height="300" width="100%"
                color="background" class="d-flex align-center justify-center" aria-label="Choose an image"
                @click="fileInput?.click()">
                Click to upload an image
              </v-sheet>
              <v-btn
v-if="store.selectedImage" :icon="mdiClose" size="small" color="error" position="absolute"
                location="top end" class="ma-2" aria-label="Clear selected image" @click="store.selectedImage = null" />
              <v-overlay
:model-value="isLoading" contained persistent :close-on-back="false"
                class="align-center justify-center" role="status" aria-label="Processing image">
                <v-progress-circular indeterminate color="primary" :size="48" />
              </v-overlay>
            </v-sheet>
            <p v-if="store.selectedImage" class="mt-2 text-body-small" aria-live="polite">
              {{
                showProcessed && selectedVariant
                  ? 'Variant ' + selectedVariant.number + ' · ' + selectedVariant.label
                  : 'Original'
              }}
            </p>
          </v-col>
          <v-col cols="12" sm="4" class="d-flex flex-column ga-3">
            <!-- The empty preview opens this same file picker through its ref. -->
             <v-select v-model="method" :items="methods" label="Method" :disabled="isLoading" />
                <v-slider v-if="method === 'whitebox'" v-model="delta" label="Whitebox Strength" :min="0" :max="1" :step="0.1" :disabled="isLoading" thumb-label />
            <CartoonSettings
              v-if="hasCartoonSettings"
              v-model:settings="settings"
              v-model:summary="summary"
              :method="method"
              :options="cartoonOptions"
              section="quick"
              :disabled="isLoading"
            />
            <v-file-input
ref="fileInput" :model-value="store.selectedImage?.file || null" label="Choose image"
              accept=".jpg,.jpeg,.png,.webp,.gif,.bmp,.tif,.tiff" variant="outlined" hide-details
              @update:model-value="handleImageUpload" />
            <v-btn
:prepend-icon="mdiUpload" color="primary" block :disabled="!store.selectedImage || isLoading"
              :loading="isLoading" @click="applyProcessing">Cartoonify image</v-btn>
          </v-col>
        </v-row>
        <!-- All parameters of the chosen pipeline, collapsed by default. -->
        <CartoonSettings
          v-if="hasCartoonSettings"
          v-model:settings="settings"
          :method="method"
          :options="cartoonOptions"
          section="custom"
          :disabled="isLoading"
          class="mt-4"
        />
        <section v-if="variants.length" class="mt-6" aria-labelledby="variants-title">
          <div class="d-flex align-center justify-space-between flex-wrap ga-2 mb-3">
            <div class="d-flex ga-2">
              <v-btn
                :variant="!showProcessed ? 'flat' : 'outlined'"
                :aria-pressed="!showProcessed"
                color="primary"
                @click="showProcessed = false"
                >Original</v-btn
              >
              <v-btn variant="text" @click="clearVariants">Clear variants</v-btn>
            </div>
          </div>
          <div class="variant-grid">
            <div
              v-for="variant in variants"
              :key="variant.id"
              class="variant-card"
              :class="{
                'variant-card--selected': showProcessed && selectedVariant?.id === variant.id
              }"
            >
              <button
                type="button"
                class="variant-select"
                :aria-label="'Show variant ' + variant.number + ': ' + variant.label"
                :aria-pressed="showProcessed && selectedVariant?.id === variant.id"
                @click="selectVariant(variant)"
              >
                <img :src="variant.url" :alt="variant.label" class="variant-thumbnail" />
                <span class="text-title-small">Variant {{ variant.number }}</span>
                <span class="text-body-small">{{ variant.label }}</span>
              </button>
              <v-btn
                :icon="mdiClose"
                size="x-small"
                variant="text"
                position="absolute"
                location="top end"
                :aria-label="'Remove variant ' + variant.number"
                @click="removeVariant(variant.id)"
              />
            </div>
          </div>
        </section>
      </v-card-text>
    </v-card>
  </v-container>
</template>

<style scoped>
.variant-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(140px, 1fr));
  gap: 12px;
}

.variant-card {
  position: relative;
  border: 2px solid #d5dbe5;
  border-radius: 8px;
  overflow: hidden;
}

.variant-card--selected {
  border-color: rgb(var(--v-theme-primary));
  background: rgba(var(--v-theme-primary), 0.06);
}

.variant-select {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: 4px;
  width: 100%;
  padding: 12px;
  border: 0;
  background: transparent;
  text-align: left;
  cursor: pointer;
}

.variant-thumbnail {
  width: 100%;
  height: 84px;
  object-fit: contain;
}
</style>
