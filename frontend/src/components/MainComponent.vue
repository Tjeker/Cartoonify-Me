<script setup>
import { onBeforeUnmount, ref, watch } from 'vue'
import { mdiClose, mdiUpload } from '@mdi/js'
import { cartoonifyImage, downloadPhoto, processingErrorMessage } from '../api'
import { MAX_UPLOAD_BYTES } from '../config'
import { addLocalPhoto, store } from '../store'
import CartoonSettings from './CartoonSettings.vue'
import PhotoPreview from './PhotoPreview.vue'

// ref() creates a value Vue tracks: use .value in JavaScript, but not in the template.
const fileInput = ref(null)
const showCartoon = ref(false)
const isLoading = ref(false)
const errorMessage = ref('')
// Chosen pipeline and its slider values; CartoonSettings fills them with the style defaults.
const method = ref('classical')
const settings = ref({})
// Short description of the current choice, e.g. "Diffusion · Studio Ghibli".
const summary = ref('')
let pendingRequest

// Every result is kept as a variant, so methods and settings can be compared side by side.
const variants = ref([])
const selectedVariant = ref(null)
let variantNumber = 0

// Discard all results and release their temporary browser URLs.
function clearVariants() {
  for (const variant of variants.value) URL.revokeObjectURL(variant.url)
  variants.value = []
  selectedVariant.value = null
  variantNumber = 0
  showCartoon.value = false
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
    clearVariants()
    errorMessage.value = ''
  },
  { flush: 'sync' }
)

onBeforeUnmount(() => {
  cancelProcessing()
  clearVariants()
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

async function applyCartoon() {
  const image = store.selectedImage
  if (!image || isLoading.value) return
  // Remember what was requested: the sliders may change while the server is working.
  const requested = { method: method.value, settings: { ...settings.value }, label: summary.value }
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
    // Send the image and the slider values to Python, then show the returned PNG.
    const result = await cartoonifyImage(
      requested.method,
      blob,
      image.name,
      requested.settings,
      controller.signal
    )
    if (controller.signal.aborted || store.selectedImage !== image) return
    const variant = {
      id: crypto.randomUUID(),
      number: ++variantNumber,
      url: URL.createObjectURL(result),
      ...requested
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

// Showing a variant also restores its method and sliders, so it can be tweaked further.
function selectVariant(variant) {
  selectedVariant.value = variant
  showCartoon.value = true
  method.value = variant.method
  settings.value = { ...variant.settings }
}

function removeVariant(id) {
  const index = variants.value.findIndex((variant) => variant.id === id)
  if (index < 0) return
  const [removed] = variants.value.splice(index, 1)
  URL.revokeObjectURL(removed.url)
  if (selectedVariant.value?.id === id) {
    const replacement = variants.value.at(-1)
    if (replacement) {
      selectVariant(replacement)
    } else {
      selectedVariant.value = null
      showCartoon.value = false
    }
  }
}
</script>

<template>
  <v-container tag="section" class="d-flex align-center justify-center fill-height" aria-labelledby="cartoon-title">
    <v-card width="100%" max-width="850" class="pa-4" elevation="1">
      <v-card-title>
        <h2 id="cartoon-title" class="my-0 text-headline">Cartoonify Me</h2>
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
v-if="store.selectedImage" v-show="!showCartoon" :image="store.selectedImage" :height="300"
                :size="720" />
              <v-img
v-if="selectedVariant" v-show="showCartoon" :src="selectedVariant.url" :transition="false" eager
                :alt="'Variant ' + selectedVariant.number + ': ' + selectedVariant.label" :height="300"
                width="100%" />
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
                showCartoon && selectedVariant
                  ? 'Variant ' + selectedVariant.number + ' · ' + selectedVariant.label
                  : 'Original'
              }}
            </p>
          </v-col>
          <v-col cols="12" sm="4" class="d-flex flex-column ga-3">
            <!-- The empty preview opens this same file picker through its ref. -->
            <v-file-input
ref="fileInput" :model-value="store.selectedImage?.file || null" label="Choose image"
              accept=".jpg,.jpeg,.png,.webp,.gif,.bmp,.tif,.tiff" variant="outlined" hide-details
              @update:model-value="handleImageUpload" />
            <v-btn
:prepend-icon="mdiUpload" color="primary" block :disabled="!store.selectedImage || isLoading"
              :loading="isLoading" @click="applyCartoon">Cartoonify</v-btn>
          </v-col>
        </v-row>
        <!-- Pipeline, style and sliders; changes apply on the next click on "Cartoonify". -->
        <v-divider class="my-4" />
        <CartoonSettings
          v-model:method="method"
          v-model:settings="settings"
          v-model:summary="summary"
          :disabled="isLoading"
        />
        <section v-if="variants.length" class="mt-6" aria-labelledby="variants-title">
          <div class="d-flex align-center justify-space-between flex-wrap ga-2 mb-3">
            <h3 id="variants-title" class="text-title-medium my-0">Variants</h3>
            <div class="d-flex ga-2">
              <v-btn
                :variant="!showCartoon ? 'flat' : 'outlined'"
                :aria-pressed="!showCartoon"
                color="primary"
                @click="showCartoon = false"
                >Original</v-btn
              >
              <v-btn variant="text" :disabled="isLoading" @click="clearVariants">Clear variants</v-btn>
            </div>
          </div>
          <div class="variant-grid">
            <div
              v-for="variant in variants"
              :key="variant.id"
              class="variant-card"
              :class="{
                'variant-card--selected': showCartoon && selectedVariant?.id === variant.id
              }"
            >
              <button
                type="button"
                class="variant-select"
                :aria-label="'Show variant ' + variant.number + ': ' + variant.label"
                :aria-pressed="showCartoon && selectedVariant?.id === variant.id"
                :disabled="isLoading"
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
