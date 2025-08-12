/** @type {import('tailwindcss').Config} */
export default {
  content: ["./index.html", "./src/**/*.{js,jsx}"],
  theme: {
    extend: {
      fontFamily: {
        sans: ['-apple-system','BlinkMacSystemFont','Segoe UI','Inter','Roboto','Helvetica','Arial','sans-serif']
      },
      boxShadow: {
        subtle: '0 1px 2px rgba(0,0,0,0.05)',
      },
      borderRadius: {
        '2xl': '1rem'
      }
    },
  },
  plugins: [],
};
