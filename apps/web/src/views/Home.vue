<script setup lang="ts">
import { useAuthStore } from '../stores/auth'

const authStore = useAuthStore()
</script>

<template>
  <main class="home">
    <h1>跨境多平台商品管理系统</h1>
    <p v-if="authStore.accessToken">已登录</p>
    <p v-else>尚未登录，请先<router-link to="/login">登录</router-link>。</p>
  </main>
</template>
