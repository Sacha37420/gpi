const axios = require('axios');
const chalk = require('chalk-v2');
const fs = require('fs');
const os = require('os');
const HomeDir = os.homedir() + '/.cadriciel';
const baseURL = 'https://cadriciel.cerema.dev/api';
//const baseURL = 'http://127.0.0.1:3000/api';

class CadricielAPI {
  constructor(token) {
    if (!token) {
      try {
        token = fs.readFileSync(HomeDir + '/account', 'utf-8');
        token = token.replace(/\n/g, '');
      } catch (e) {
        console.log(e);
        console.log(
          chalk.bold('  [AUTH] ') +
            chalk.red(
              ' Vous devez être authentifié pour utiliser cette fonctionnalité.'
            )
        );
        return process.exit(1);
      }
    }
    this.client = axios.create({
      baseURL: baseURL,
      timeout: 10000,
      headers: { Authorization: 'Bearer ' + token },
    });
  }

  async get(url, params = {}) {
    try {
      const response = await this.client.get(url, { params });
      return response.data;
    } catch (error) {
      throw error;
    }
  }

  async post(url, data = {}) {
    try {
      const response = await this.client.post(url, data);
      return response.data;
    } catch (error) {
      throw error;
    }
  }
  async put(url, data = {}) {
    try {
      const response = await this.client.put(url, data);
      return response.data;
    } catch (error) {
      throw error;
    }
  }

  async patch(url, data = {}) {
    try {
      const response = await this.client.patch(url, data);
      return response.data;
    } catch (error) {
      throw error;
    }
  }

  async delete(url, data = {}) {
    try {
      const response = await this.client.delete(url, { data });
      return response.data;
    } catch (error) {
      throw error;
    }
  }

  async downloadFile(url, savePath) {
    try {
      const response = await this.client.get(url, {
        responseType: 'arraybuffer',
      });
      fs.writeFileSync(savePath, response.data);
    } catch (error) {
      console.error(
        chalk.bold.red('❌ Erreur lors du téléchargement du fichier')
      );
    }
  }
}

module.exports = CadricielAPI;
