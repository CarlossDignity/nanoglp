import React from 'react'
import ReactDOM from 'react-dom/client'
import { BrowserRouter } from 'react-router-dom'
import App from './App.jsx'
import { AuthProvider } from './state/AuthContext.jsx'
import { PreferencesProvider } from './state/PreferencesContext.jsx'
import { MockStoreProvider } from './state/MockStore.jsx'
import { installPreloadErrorRecovery } from './services/appVersion.js'
import './index.css'

installPreloadErrorRecovery();

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    <BrowserRouter>
      <PreferencesProvider>
        <AuthProvider>
          <MockStoreProvider>
            <App />
          </MockStoreProvider>
        </AuthProvider>
      </PreferencesProvider>
    </BrowserRouter>
  </React.StrictMode>,
)
