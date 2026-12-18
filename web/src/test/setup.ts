import { configure } from '@testing-library/react'
import { beforeEach } from 'vitest'

// The project chip choice lives in localStorage; every test starts from "All projects".
beforeEach(() => localStorage.clear())

// A file's first render runs the page's code for the first time (each file gets fresh modules and a fresh jsdom):
// about four times slower than the same render later in the file, and past the 1000 ms default of findBy*/waitFor
// when several gates share the machine (issue #53). A wait still ends the moment its element shows, so a green run
// takes no longer; a screen that never renders still fails, with Testing Library's "Unable to find" and the DOM,
// after 5 s, inside the 15 s test limit in vite.config.ts.
configure({ asyncUtilTimeout: 5000 })
