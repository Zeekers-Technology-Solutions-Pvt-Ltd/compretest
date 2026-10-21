import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

export default defineConfig({
  plugins: [react()],

  server: {
    host: '127.0.0.1',
    port: 4000,

    proxy: {
      '/auth': 'http://localhost:8000',

      '/user': 'http://localhost:8000',

      '/ws': {
        target: 'ws://localhost:8000',
        ws: true,
      },

      '/admin': {
        target: 'http://localhost:8000',

        bypass(req) {
          const accept = req.headers['accept'] || ''

          if (
            accept.includes('text/html') &&
            !accept.includes('application/json')
          ) {
            return '/index.html'
          }

          return undefined
        },
      },
    },
  },
})