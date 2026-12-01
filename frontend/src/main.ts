import { mount } from 'svelte';
import App from './App.svelte';
import '@fontsource-variable/manrope';
import '@fontsource-variable/rubik';
import './style.css';

mount(App, { target: document.getElementById('app')! });
