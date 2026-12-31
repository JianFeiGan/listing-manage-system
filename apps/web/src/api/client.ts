import axios from 'axios'

// 统一 API 客户端：baseURL 留空，开发经 Vite 代理转发 /api 到 gateway，生产由 nginx 转发
export const apiClient = axios.create({
  baseURL: '',
  timeout: 15000,
})

export interface LoginResponse {
  access_token: string
  refresh_token: string
  token_type: string
}
