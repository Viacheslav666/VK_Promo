import { defineConfig } from 'vite';

// S1: deliberately no proxy or external target before the contract and session are available.
export default defineConfig({server: {host: '127.0.0.1'}});
