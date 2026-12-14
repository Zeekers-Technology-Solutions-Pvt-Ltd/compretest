'use client'

import { ThemeProvider } from '../context/ThemeContext'
import { AuthProvider } from '../context/AuthContext'
import { ToastProvider } from '../context/ToastContext'
import { DialogHost } from '../components/AppDialog'
import { DataProvider } from '../context/DataContext'
import DocumentTitle from '../components/DocumentTitle'

export default function Providers({ children }) {
  return (
    <ThemeProvider>
      <AuthProvider>
        <ToastProvider>
          <DataProvider>
            <DocumentTitle />
            {children}
          </DataProvider>
          <DialogHost />
        </ToastProvider>
      </AuthProvider>
    </ThemeProvider>
  )
}