FROM php:8.1-cli@sha256:76e563191d1ade120313a8736df24154d21da5155c0756f147c0b01bd19d9087

RUN docker-php-ext-install pdo_mysql

WORKDIR /legacy
COPY public /legacy/public
COPY src /legacy/src

EXPOSE 8080

CMD ["php", "-S", "0.0.0.0:8080", "-t", "/legacy/public", "/legacy/public/index.php"]
