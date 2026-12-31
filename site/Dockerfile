# The memvine.dev homepage: static files behind nginx. Railway sets PORT; nginx's template
# support fills it into the listen directive at start.
FROM nginx:1.27-alpine
ENV PORT=8080
COPY nginx.conf.template /etc/nginx/templates/default.conf.template
COPY index.html how-it-works.html terms.html privacy.html styles.css theme.css new.css memory-flow.js icon.svg orders-add.png orders-recall.png home-made.png home-decide.png home-yours.png home-team.png home-made-phone.png home-decide-phone.png home-yours-phone.png home-team-phone.png og-v2.png robots.txt sitemap.xml /usr/share/nginx/html/
# The previous URL can still be requested by scrapers with cached HTML.
COPY og-v2.png /usr/share/nginx/html/og.png
EXPOSE 8080
