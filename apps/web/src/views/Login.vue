<script setup lang="ts">
import { inject, ref } from 'vue'
import { isAxiosError } from 'axios'
import { useAuthStore } from '../stores/auth'

type LoginFn = (email: string, password: string, tenantSlug?: string) => Promise<void>

// 允许测试或上层通过 provide('login') 注入登录实现；未注入时回退到 auth store
const injectedLogin = inject<LoginFn | undefined>('login', undefined)
const login: LoginFn = injectedLogin ?? useAuthStore().login

const email = ref('')
const password = ref('')
const tenantSlug = ref('')
const errorMessage = ref('')
const submitting = ref(false)

function resolveErrorMessage(err: unknown): string {
  if (isAxiosError<{ message?: string }>(err)) {
    const message = err.response?.data?.message
    if (message) return message
  }
  if (err instanceof Error) return err.message
  return '登录失败'
}

async function handleSubmit(): Promise<void> {
  errorMessage.value = ''
  submitting.value = true
  try {
    // 租户标识留空时仅传两个参数（由 store 校验并提示），填写时传入租户标识
    const slug = tenantSlug.value.trim()
    await (slug ? login(email.value, password.value, slug) : login(email.value, password.value))
  } catch (err) {
    errorMessage.value = resolveErrorMessage(err)
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="login-page">
    <form class="login-form" @submit.prevent="handleSubmit">
      <h1>登录</h1>
      <label>
        邮箱
        <input
          v-model="email"
          name="email"
          type="email"
          autocomplete="username"
          required
        />
      </label>
      <label>
        密码
        <input
          v-model="password"
          name="password"
          type="password"
          autocomplete="current-password"
          required
        />
      </label>
      <label>
        租户标识
        <input
          v-model="tenantSlug"
          name="tenant_slug"
          type="text"
          autocomplete="organization"
          placeholder="租户 slug（如 acme）"
        />
      </label>
      <p v-if="errorMessage" class="login-error" role="alert">{{ errorMessage }}</p>
      <button type="submit" :disabled="submitting">登录</button>
    </form>
  </div>
</template>

<style scoped>
.login-page {
  display: flex;
  justify-content: center;
  padding: 80px 16px;
}

.login-form {
  display: flex;
  flex-direction: column;
  gap: 12px;
  width: 320px;
}

.login-form label {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.login-error {
  color: #d03050;
}
</style>
